import sys
import time
from pathlib import Path

DASH = Path(__file__).resolve().parents[1] / "dashboard"
sys.path.insert(0, str(DASH))
from hot_reload import reload_stale  # noqa: E402


def test_changed_helper_module_is_reloaded(tmp_path, monkeypatch):
    """Deploy-ийн дараа файл нь өөрчлөгдсөн модуль шинэ функцтэйгээ дахин ачаалагдана (Streamlit Cloud-ийн ImportError)."""
    mod_file = tmp_path / "mba_tmp_helper.py"
    mod_file.write_text("def old():\n    return 1\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    import mba_tmp_helper
    assert reload_stale(tmp_path) == []  # эхний удаа зөвхөн тэмдэглэнэ
    time.sleep(0.01)
    mod_file.write_text("def old():\n    return 1\n\n\ndef new():\n    return 2\n")
    import os
    st = mod_file.stat()
    os.utime(mod_file, (st.st_atime, st.st_mtime + 5))
    assert reload_stale(tmp_path) == ["mba_tmp_helper"]
    assert sys.modules["mba_tmp_helper"].new() == 2
    assert reload_stale(tmp_path) == []  # өөрчлөлтгүй бол дахин ачаалахгүй
    sys.modules.pop("mba_tmp_helper", None)
