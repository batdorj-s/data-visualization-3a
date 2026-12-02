"""Шинэ код deploy хийгдэхэд хуучин туслах модуль санах ойд үлдэхээс сэргийлнэ.

Streamlit (Streamlit Community Cloud ч мөн) шинэ commit татахад зөвхөн хуудасны скриптийг дахин ажиллуулдаг бөгөөд
`plots`, `ui`, `src.insights` зэрэг импортолсон модулийг sys.modules-д хуучнаар нь үлдээдэг. Тэгвэл шинэ хуудас хуучин
модулиас шинэ функц импортлох гэж ImportError өгнө. Энэ модуль төслийн хавтас доторх модуль бүрийн файлын өөрчлөгдсөн
хугацааг (mtime) хянаж, өөрчлөгдсөн бол дахин ачаална. Дараалал: эхлээд src.* (бусад нь тэднээс хамаардаг), дараа нь
dashboard-ийн туслах модулиуд.
"""
import importlib
import sys
from pathlib import Path

_ATTR = "_mba_mtime"
HELPER_ORDER = ("data_access", "ui", "plots", "coach", "import_view")


def _project_modules(root: Path) -> list:
    root = root.resolve()
    mods = []
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if not f or name == __name__ or name == "__main__":
            continue
        try:
            Path(f).resolve().relative_to(root)
        except ValueError:
            continue
        if "/views/" in f.replace("\\", "/"):  # хуудасны скриптийг Streamlit өөрөө ажиллуулдаг
            continue
        mods.append((name, mod))
    rank = {n: i for i, n in enumerate(HELPER_ORDER)}
    return sorted(mods, key=lambda nm: (0 if nm[0].startswith("src") else 1, rank.get(nm[0], 99), nm[0]))


def reload_stale(root: Path) -> list[str]:
    """Өмнөх ачааллаас хойш файл нь өөрчлөгдсөн модулиудыг дахин ачаалж, нэрсийг нь буцаана."""
    reloaded = []
    for name, mod in _project_modules(root):
        try:
            mtime = Path(mod.__file__).stat().st_mtime
        except OSError:
            continue
        seen = getattr(mod, _ATTR, None)
        if seen is not None and seen != mtime:
            mod = importlib.reload(mod)
            reloaded.append(name)
        setattr(sys.modules[name], _ATTR, mtime)
    return reloaded
