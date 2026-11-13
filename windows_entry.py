"""Native frozen launcher. Build with tools/build_windows.py; no installed Python needed."""
import multiprocessing


if __name__ == '__main__':
    # Before importing the app: frozen spawn workers re-enter this executable.
    multiprocessing.freeze_support()
    from windows_runtime import main
    raise SystemExit(main())
