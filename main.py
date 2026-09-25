"""Launch the desktop by default; retain the Phase 1 command-line tools."""
import sys

if __name__ == "__main__":
    arguments = sys.argv[1:]
    if arguments and arguments[0] == "--smoke-test":
        from facility_rating_app.packaging_smoke import main as smoke_test
        raise SystemExit(smoke_test(arguments[1:]))
    if any(arg.split("=", 1)[0] in {"--cli", "--seed-demo", "--calculate"} for arg in arguments):
        from facility_rating_app.cli import main
        arguments = [arg for arg in arguments if arg != "--cli"]
    else:
        from facility_rating_app.gui.app import main
    raise SystemExit(main(arguments))
