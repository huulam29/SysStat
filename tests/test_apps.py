from spike_log.apps import app_name


def test_helper_grouped_under_outermost_bundle():
    exe = ("/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Versions/1"
           "/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer)")
    assert app_name(exe, "Google Chrome Helper (Renderer)") == "Google Chrome"


def test_plain_process_keeps_name():
    assert app_name("/usr/bin/python3", "python3") == "python3"


def test_no_exe_falls_back_to_name():
    assert app_name(None, "kernel_task") == "kernel_task"
    assert app_name(None, None) == "?"
