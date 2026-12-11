# NidusLab PDF chatbot

The project will answer questions using evidence from a selected PDF. The default document for the NidusLab assignment is *Machine Learning Essentials*. Phase 0 provides the installable Python package and local configuration. See the [roadmap](PROJECT_STATE.md#development-roadmap) for implementation status.

## Local setup

Open PowerShell in the repository root. Use a Python 3.12 interpreter and confirm that the command launches a real executable. If `python` resolves to a Windows Store alias, set `$python312` to the full path of an installed Python 3.12 executable.

```powershell
$python312 = 'python'  # Use the full executable path if needed.
& $python312 -c "import sys; print(sys.executable, sys.version)"
& $python312 -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip --version
& $py -m pip install -r requirements.lock
& $py -m pip install --no-deps -e .
& $py -m pip check
& $py -m pytest -q
```

The lock records the core and test dependencies verified on Windows with Python 3.12. To resolve development dependencies from `pyproject.toml` when updating the lock, use a fresh environment and `& $py -m pip install -e ".[dev]"` before freezing.

## Local configuration

The setup checks run without a PDF or Gemini credentials. `Settings()` reads the process environment and an optional `.env` in the current directory. The environment takes precedence, and the default data directory is `data` relative to the working directory.

For later provider integration, copy [`.env.example`](.env.example) to `.env` if you do not already have one. Keep `GOOGLE_API_KEY` in an ignored local `.env` or the server environment. Store local PDFs, indexes, and generated outputs under `data/` or in a temporary directory.

## Optional Docling benchmark

Install the benchmark extra in a separate environment to reproduce PDF extraction. Put the textbook PDF at the input path below or substitute the path to your local copy. Docling downloads model weights on first use.

```powershell
$benchmarkEnv = Join-Path ([System.IO.Path]::GetTempPath()) 'niduslab-docling-venv'
& $python312 -m venv $benchmarkEnv
$benchmarkPython = Join-Path $benchmarkEnv 'Scripts\python.exe'
& $benchmarkPython -m pip install -e ".[benchmark]"
& $benchmarkPython scripts/benchmark_docling.py 'data/Machine_Learning_Essentials.pdf' 'data/benchmark-baseline'
& $benchmarkPython scripts/benchmark_docling.py 'data/Machine_Learning_Essentials.pdf' 'data/benchmark-formulas' --enrich-formulas --pages 11 20
```

See the [benchmark report](DOCLING_BENCHMARK.md#reproduce) for the tested extraction settings and results.
"# AI-PDF-Reader" 
