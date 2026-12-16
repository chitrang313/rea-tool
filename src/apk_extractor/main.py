import sys


def main():
    if "--portable" not in sys.argv:
        try:
            from .ui.qt_window import launch
        except ModuleNotFoundError as exc:
            if exc.name != "PySide6":
                raise
        else:
            return launch()
    from .ui.portable import launch
    return launch()


if __name__ == "__main__":
    main()
