"""In a source checkout, `freemocap_sdk` lies in two folders (server and stream). PyInstaller sees only the first by itself."""
import freemocap_sdk


def pre_safe_import_module(api):
    for folder in freemocap_sdk.__path__:
        api.append_package_path(folder)
