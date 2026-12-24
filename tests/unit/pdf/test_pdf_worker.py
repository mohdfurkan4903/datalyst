import subprocess
import sys

START_WORKER_UP_TO_THE_LOCK = """
import sys
from datalyst.core import isolated

def print_loaded_modules(*args, **options):
    print(*sorted({name.split(".")[0] for name in sys.modules}))
    sys.exit()

isolated.limit = print_loaded_modules
from datalyst.pdf import worker
sys.argv = ["worker", "read-text", "any.pdf"]
worker.main()
"""


def test_libraries_that_read_files_load_only_after_the_process_is_locked():
    result = subprocess.run(
        [sys.executable, "-c", START_WORKER_UP_TO_THE_LOCK],
        capture_output=True,
        text=True,
        check=True,
    )
    loaded = set(result.stdout.split())
    assert "datalyst" in loaded
    assert loaded.isdisjoint(
        {"pypdfium2", "pdfplumber", "PIL", "cv2", "numpy", "onnxruntime", "rapidocr"}
    )
