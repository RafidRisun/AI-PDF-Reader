import sys


def test_package_imports_on_supported_python():
    import app

    assert app.__name__ == "app"
    assert sys.version_info >= (3, 12)
