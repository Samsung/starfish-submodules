#!/usr/bin/env python

import argparse
import os
import pickle
import pprint
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from functools import lru_cache, partial
from itertools import zip_longest
from math import log10
from tempfile import TemporaryDirectory

from starfish_idl_reader import gen_ir_from_file, merge_irs, apply_types
from starfish_interface_collection import gen_interface_collection

try:
  from jinja2 import Environment, FileSystemBytecodeCache, FileSystemLoader
except ImportError:
  print("Error: Jinja2 not found")
  print("Exiting...")
  sys.exit(1)

STRICT_MODE = False

IR_EXT = ".txt"
SCRIPT_PATH = os.path.dirname(os.path.abspath(__file__))
TEMPLATES_PATH = os.path.join(SCRIPT_PATH, 'templates')
STARFISH_PATH = os.path.join(SCRIPT_PATH, '..', '..')

NON_NULLABLE_TYPE_KINDS = ['StringType', 'PrimitiveType', 'Dictionary', 'SequenceOf', 'FrozenArrayOf', 'ObservableArrayOf', 'UnionType', 'Enum', 'Undefined', 'Typeref']
STRING_TYPE_KINDS = ['StringType', 'Enum']
POINTER_TYPE_KINDS = ['Typeref', 'Callback', 'Promise', 'SpecialType']
NUMBER_TYPE_NAMES = ['short', 'long', 'long long', 'float', 'double', 'unsigned long', 'unsigned short', 'unsigned long long']
STRONG_TYPE_KINDS = ['Sequence', 'Dictionary', 'Typeref', 'Promise', 'SpecialType']
HAS_SEQUENCE_TYPE_KINDS = ['MediaTrackConstraints']

class SubprocessWorkers:
  """Run ordered batches without a multiprocessing queue or shared semaphore."""

  def __init__(self, max_workers):
    self.max_workers = max_workers

  def map(self, function, tasks, chunksize=1):
    tasks = list(tasks)
    batch_count = min(self.max_workers, (len(tasks) + chunksize - 1) // chunksize)
    if not batch_count:
      return

    with TemporaryDirectory(prefix="starfish-binding-batches-") as directory, ExitStack() as stack:
      workers = []
      for index in range(batch_count):
        input_path = os.path.join(directory, "input-{}".format(index))
        output_path = os.path.join(directory, "output-{}".format(index))
        with open(input_path, 'wb') as stream:
          pickle.dump((function, tasks[index::batch_count]), stream, pickle.HIGHEST_PROTOCOL)
        command = [sys.executable, __file__, "--worker-batch", input_path, output_path]
        # Let CPython use posix_spawn. The regular launch can exit before exec
        # on older ARM QEMU user mode. Python opens these files close-on-exec.
        process = stack.enter_context(subprocess.Popen(command, close_fds=False))
        workers.append((process, output_path))

      results = []
      for process, output_path in workers:
        status = process.wait()
        if status:
          raise RuntimeError("Binding worker exited with status {}".format(status))
        with open(output_path, 'rb') as stream:
          results.append(pickle.load(stream))

    # A batch contains every Nth input. Interleave the results in input order.
    missing = object()
    for row in zip_longest(*results, fillvalue=missing):
      yield from (result for result in row if result is not missing)

def run_worker_batch(input_path, output_path):
  # The parent creates both paths in its private temporary directory.
  with open(input_path, 'rb') as stream:
    function, tasks = pickle.load(stream)
  with open(output_path, 'wb') as stream:
    pickle.dump(list(map(function, tasks)), stream, pickle.HIGHEST_PROTOCOL)

def binding_tasks(ir):
  for interface in ir['interfaces'].values():
    if interface.get('unimplemented', False):
      continue
    if interface.get('partial_interface', False):
      continue
    yield interface, interface['name'] + 'Binding.cpp', 'base_module.cpp'

  for dictionary in ir['dictionaries'].values():
    if dictionary.get('unimplemented', False):
      continue
    yield dictionary, dictionary['name'] + 'Binding.cpp', 'base_dictionary.cpp'

  for union in ir['unions'].values():
    if union.get('unimplemented', False):
      continue
    yield union, union['name'] + 'Union.h', 'base_union.h'
    yield union, union['name'] + 'Binding.cpp', 'base_union.cpp'

def render_binding(task, args, cache_dir):
  ir, out_name, template = task
  context = dict(ir, args=args)
  env = binding_environment(args.root_path, cache_dir)
  code = env.get_template(template).render(**context)
  ir_log = (ir['name'] + 'Idl' + IR_EXT, pprint.pformat(context)) if args.log_idl else None
  return out_name, code, ir_log

def generate_code(ir, args, workers, cache_dir):
  print("Generating binding code...")
  binding_path = os.path.join(STARFISH_PATH, args.out_path)
  gen_interface_collection(ir['interfaces'], binding_path, STRICT_MODE)

  # Publish in generation order, including IR logs shared by a union's two files.
  render = partial(render_binding, args=args, cache_dir=cache_dir)
  tasks = binding_tasks(ir)
  results = workers.map(render, tasks, chunksize=4) if workers else map(render, tasks)
  for out_name, code, ir_log in results:
    with open(os.path.join(binding_path, out_name), 'w') as w:
      w.write(code)
    print("> Generated Code \"{}\"".format(out_name))
    if ir_log:
      path, contents = ir_log
      with open(os.path.join(binding_path, path), 'w') as w:
        w.write(contents)
      print("Logged IR to \"{}\"".format(path))

def idl_tasks(dir_path):
  for root, _, files in os.walk(dir_path):
    for filename in files:
      if os.path.splitext(filename)[-1] != '.idl':
        continue
      unimplemented = 'unimpl_' in filename
      if STRICT_MODE or not unimplemented:
        yield os.path.join(root, filename), unimplemented

def parse_idl(task):
  file_path, unimplemented = task
  return task, gen_ir_from_file(file_path, treat_as_unimpl=unimplemented)

def parsed_idls(dir_path, workers):
  tasks = idl_tasks(dir_path)
  if workers is None:
    yield from map(parse_idl, tasks)
    return

  # PLY can write its tables on the first parse of a clean checkout.
  # Finish that parse before workers can try to build the same tables.
  first = next(tasks, None)
  if first is not None:
    yield parse_idl(first)
    yield from workers.map(parse_idl, tasks, chunksize=8)

def prerun_all(dir_path, file_alone=None, workers=None):
  result = {}
  file_result = None
  # Executor.map preserves input order even when a later file finishes first.
  for (file_path, unimplemented), ir in parsed_idls(dir_path, workers):
    merge_irs(result, ir)
    if not unimplemented and file_path == file_alone:
      print("Generated IR from {}".format(file_path))
      file_result = ir
  apply_types(result, result)
  # pprint.pprint(result, indent='2')
  if file_result:
    apply_types(file_result, file_result)
    return result, file_result
  else:
    return result

def filter_assert_true(errmsg, v):
  if v:
    print(errmsg)
    sys.exit(1)
  return ''

def filter_assert_false(errmsg, v):
  return filter_assert_true(errmsg, not v)

def filter_to_argument_syntax(prefix, start, end):
  if start == end:
    return ''
  result = prefix + str(start)
  for idx in range(start + 1, end):
    result = result + ', ' + prefix + str(idx)
  return result

def filter_first_word_capitalize(word):
  if not (isinstance(word, str) or isinstance(word, unicode)):
    return word

  if len(word) == 0:
    return word

  return word[0].upper() + word[1:]

def filter_to_header_path(inputtxt, root_dir):
  return inputtxt.replace(root_dir, '') + '.h'

def filter_to_union_header_path(union_name):
  return union_name + 'Union.h'

def filter_digit(num):
  return int(log10(num)) + 1

@lru_cache(maxsize=1)
def binding_environment(root_path, cache_dir):
  root_dir = root_path if root_path.endswith('/') else root_path + '/'
  cache = FileSystemBytecodeCache(cache_dir) if cache_dir else None
  env = Environment(loader=FileSystemLoader(TEMPLATES_PATH), trim_blocks=True,
                    lstrip_blocks=True, auto_reload=False, bytecode_cache=cache)
  # Set custom filters
  env.filters['assert_true'] = filter_assert_true
  env.filters['assert_false'] = filter_assert_false
  env.filters['to_arg_syntax'] = filter_to_argument_syntax
  env.filters['first_word_capitalize'] = filter_first_word_capitalize
  env.filters['to_h_path'] = partial(filter_to_header_path, root_dir=root_dir)
  env.filters['to_union_h_path'] = filter_to_union_header_path
  env.filters['digit'] = filter_digit

  # Set globals
  env.globals['non_nullable_type_kinds'] = NON_NULLABLE_TYPE_KINDS
  env.globals['string_type_kinds'] = STRING_TYPE_KINDS
  env.globals['pointer_type_kinds'] = POINTER_TYPE_KINDS
  env.globals['strong_type_kinds'] = STRONG_TYPE_KINDS
  env.globals['number_type_names'] = NUMBER_TYPE_NAMES
  env.globals['strict_mode'] = STRICT_MODE
  env.globals['has_sequence_type_kinds']= HAS_SEQUENCE_TYPE_KINDS

  return env

def prepare_template(name, root_path, cache_dir):
  binding_environment(root_path, cache_dir).get_template(name)

def default_jobs():
  if hasattr(os, 'process_cpu_count'):
    cpus = os.process_cpu_count()
  elif hasattr(os, 'sched_getaffinity'):
    cpus = len(os.sched_getaffinity(0))
  else:
    cpus = os.cpu_count()
  return min(cpus or 1, 16)

if __name__ == "__main__":
  if len(sys.argv) == 4 and sys.argv[1] == "--worker-batch":
    run_worker_batch(*sys.argv[2:])
    sys.exit(0)

  argparser = argparse.ArgumentParser()
  argparser.add_argument("root_path", help="root directory to start")
  argparser.add_argument("out_path", help="output directory")
  argparser.add_argument("-f", "--file", help="specify an idl file")
  argparser.add_argument("-l", "--log-idl", action='store_true',
                         dest="log_idl", help="flag to log idl")
  argparser.add_argument("--exposed", default="Window", choices=["Window", "Worker"],
                         help="collect interfaces of the exposed module(Window or Worker)")
  argparser.add_argument("-j", "--jobs", type=int, default=default_jobs(),
                         help="number of IDL parsing and rendering processes (default: up to 16)")

  argparser.add_argument("--subprocess-workers", action="store_true",
                         help="use subprocess batches for parallel generation")

  args = argparser.parse_args()
  jobs = args.jobs
  subprocess_workers = args.subprocess_workers
  if jobs < 1:
    argparser.error("--jobs must be at least 1")
  # Keep build parallelism out of template arguments and logged IR.
  del args.jobs, args.subprocess_workers

  if not os.path.isdir(args.root_path):
    print('ERR: Invalid root path \'' + args.root_path + '\'')
    sys.exit(1)
  if args.file is not None and \
     (not os.path.isfile(args.file) or not args.file.endswith('.idl')):
    print('ERR: Invalid file \'' + args.file + '\'')
    sys.exit(1)
  if not os.path.exists(args.out_path):
    os.makedirs(args.out_path)

  with ExitStack() as stack:
    workers = None
    cache_dir = None
    preparation = ()
    if jobs > 1:
      cache_dir = stack.enter_context(TemporaryDirectory(prefix="starfish-binding-"))
      env = binding_environment(args.root_path, cache_dir)
      prepare = partial(prepare_template, root_path=args.root_path, cache_dir=cache_dir)
      if subprocess_workers:
        workers = SubprocessWorkers(jobs)
        # Populate the cache without launching a separate set of workers.
        for template in env.list_templates():
          prepare(template)
      else:
        workers = stack.enter_context(ProcessPoolExecutor(max_workers=jobs))
        # Compile alongside IDL parsing and let all workers reuse the bytecode.
        preparation = workers.map(prepare, env.list_templates())

    ir = prerun_all(args.root_path, args.file, workers)
    for _ in preparation:
      pass
    if args.file is not None:
      _, ir = ir
    generate_code(ir, args, workers, cache_dir)
