import atexit
import gc
import logging
import multiprocessing
import os
import subprocess
import sys
import time

_FROZEN = getattr(sys, 'frozen', False)
_GL_PROBE_ARG = '--gl-probe'

gc.disable()
sys.setswitchinterval(0.02)

if _FROZEN and (sys.stdout is None or sys.stderr is None):
    _devnull = open(os.devnull, 'w')
    sys.stdout = sys.stdout or _devnull
    sys.stderr = sys.stderr or _devnull

if sys.platform.startswith('linux'):
    if _GL_PROBE_ARG in sys.argv:
        os.environ['QT_QPA_PLATFORMTHEME'] = ''
    else:
        _theme = os.environ.get('QT_QPA_PLATFORMTHEME', '')
        if _theme in ('', 'gtk', 'gtk2', 'gtk3'):
            os.environ['QT_QPA_PLATFORMTHEME'] = 'xdgdesktopportal'

logger = logging.getLogger(__name__)

_PROJECT_ROOT = (getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
                 if _FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from src.core.import_guard import block_optional_imports

block_optional_imports()


def _cleanup_stale_temp() -> None:
    import shutil
    import tempfile
    temp_dir = os.path.join(os.environ.get('TEMP', tempfile.gettempdir()), 'PiraChest')
    now = time.time()
    try:
        with os.scandir(temp_dir) as it:
            for entry in it:
                try:
                    if entry.is_dir() and (now - entry.stat().st_mtime) > 7 * 86400:
                        shutil.rmtree(entry.path, ignore_errors=True)
                except OSError:
                    continue
    except OSError:
        pass


def _log_startup_environment() -> None:
    import platform
    from src.core.config import VERSION_LABEL, paths
    version = VERSION_LABEL
    try:
        import PySide6
        pyside = PySide6.__version__
    except Exception:
        pyside = 'unknown'
    try:
        logger.info(
            'Environment: version=%s python=%s platform=%s release=%s machine=%s frozen=%s pid=%s cpus=%s pyside=%s',
            version, sys.version.split()[0], platform.system(), platform.release(), platform.machine(),
            _FROZEN, os.getpid(), os.cpu_count(), pyside)
        logger.info('Paths: app_data=%s cwd=%s qt_platform=%s',
                    paths.app_data_dir, os.getcwd(), os.environ.get('QT_QPA_PLATFORM', ''))
    except Exception:
        logger.exception('Failed to log startup environment')


def _disable_acrylic() -> None:
    if sys.platform != 'win32':
        return
    try:
        from qframelesswindow.windows import AcrylicWindow
        from qframelesswindow.windows.window_effect import WindowsWindowEffect as _E
        for name in ('enableBlurBehindWindow', 'disableBlurBehindWindow', 'setAcrylicEffect'):
            setattr(_E, name, lambda self, *a, **k: None)
        AcrylicWindow.refreshBackgroundBlurEffect = lambda self: None

        def _update(self):
            from PySide6.QtCore import Qt
            top = Qt.WindowType.WindowStaysOnTopHint if self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint else 0
            self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint | top)
            self.windowEffect.addWindowAnimation(self.winId())
            self.windowEffect.addShadowEffect(self.winId())
        AcrylicWindow.updateFrameless = _update
    except Exception:
        logger.debug('acrylic patch skipped', exc_info=True)


def _gl_probe() -> int:
    try:
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        from src.core.theme import opengl_available
        return 0 if opengl_available() else 3
    except Exception:
        return 4


def _linux_gl_preflight() -> None:
    """Probe OpenGL in a child process so Qt's GLX abort cannot kill the app."""
    if not sys.platform.startswith('linux'):
        return
    if os.environ.get('PIRACHEST_GL_DISABLED') == '1':
        return
    if os.environ.get('QT_XCB_GL_INTEGRATION', '').strip().lower() == 'none':
        os.environ['PIRACHEST_GL_DISABLED'] = '1'
        logger.info('OpenGL disabled via QT_XCB_GL_INTEGRATION=none')
        return
    cmd = [sys.executable]
    if not _FROZEN:
        cmd.append(os.path.abspath(__file__))
    cmd.append(_GL_PROBE_ARG)
    base = os.environ.copy()
    base.pop('PIRACHEST_GL_DISABLED', None)
    candidates = [('default', {})]
    if not base.get('QT_XCB_GL_INTEGRATION'):
        candidates.append(('egl', {'QT_XCB_GL_INTEGRATION': 'xcb_egl'}))
    candidates.append(('software', {
        'LIBGL_ALWAYS_SOFTWARE': '1',
        'QT_XCB_GL_INTEGRATION': base.get('QT_XCB_GL_INTEGRATION') or 'xcb_glx',
    }))
    for label, updates in candidates:
        env = base.copy()
        env.update(updates)
        try:
            result = subprocess.run(
                cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=20)
        except Exception as exc:
            logger.debug('OpenGL preflight (%s) could not run: %s', label, exc)
            continue
        if result.returncode == 0:
            os.environ.update(updates)
            logger.info('OpenGL preflight succeeded (%s)', label)
            return
        logger.debug('OpenGL preflight (%s) exited with %s', label, result.returncode)
    os.environ['PIRACHEST_GL_DISABLED'] = '1'
    os.environ['QT_XCB_GL_INTEGRATION'] = 'none'
    logger.warning('OpenGL 3.3 is unavailable; continuing with software-rendered UI')


def main() -> int:
    if _GL_PROBE_ARG in sys.argv:
        return _gl_probe()
    multiprocessing.freeze_support()
    _disable_acrylic()
    from src.core.config import settings
    from src.gui.main_window import (
        configure_logging,
        install_exception_hooks,
        install_qt_message_handler,
    )
    configure_logging(settings.log_to_file)
    install_exception_hooks()
    install_qt_message_handler()
    logger.info('Starting PiraChest (python %s, frozen=%s, file logging=%s)',
                sys.version.split()[0], _FROZEN, settings.log_to_file)
    _log_startup_environment()
    _linux_gl_preflight()

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication
    if not sys.platform.startswith('linux'):
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)

    from src.gui.main_window import MainWindow, create_application
    from src.core.config import APP_NAME
    app = create_application(sys.argv)
    app.setApplicationName(APP_NAME)

    from src.core.config import (SingleInstance, ensure_associations_repaired, extract_cli_targets)
    initial_targets = extract_cli_targets(sys.argv[1:])

    window = None
    pending_args: list = []

    def _deliver_args(args) -> None:
        if window is not None:
            window.handle_external_args(args)
        else:
            pending_args.append(args)

    instance = SingleInstance()
    if not instance.try_acquire(sys.argv[1:], _deliver_args):
        sys.exit(0)

    window = MainWindow(initial_targets=initial_targets)
    for args in pending_args:
        window.handle_external_args(args)
    pending_args.clear()

    from src.core.theme import go_live_theme
    go_live_theme()

    from src.core import system as host
    host.set_efficiency_mode(settings.efficiency_mode)

    def _deferred_temp_cleanup() -> None:
        from src.core.updater import cleanup_update_staging
        from src.core.worker import Priority, submit
        submit(_cleanup_stale_temp, priority=Priority.PREFETCH)
        submit(cleanup_update_staging, priority=Priority.PREFETCH)

    QTimer.singleShot(12000, _deferred_temp_cleanup)

    if settings.associations_enabled:
        def _deferred_assoc():
            try:
                ensure_associations_repaired()
            except Exception:
                logger.warning('Association repair failed', exc_info=True)
        QTimer.singleShot(18000, _deferred_assoc)

    logger.info('GUI application started')
    if hasattr(gc, 'freeze'):
        gc.freeze()
    gc.set_threshold(20000, 50, 100)
    gc.enable()
    return app.exec()


if __name__ == '__main__':
    exit_code = 1
    try:
        exit_code = main() or 0
    except SystemExit as exc:
        if isinstance(exc.code, int):
            exit_code = exc.code
        elif exc.code is None:
            exit_code = 0
    except Exception:
        logger.exception('Fatal error')
    finally:
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        try:
            atexit._run_exitfuncs()
        except Exception:
            pass
        try:
            from src.gui.main_window import shutdown_logging
            shutdown_logging()
        except Exception:
            pass
        os._exit(exit_code)
