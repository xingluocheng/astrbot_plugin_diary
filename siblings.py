"""六件套关联提示：装了任意一个，就提醒主人还差哪几个，只提醒一次。

六个插件（selfie / pcagent / diary / intimacy / qzone_mood / help）里各放一份
同样的文件，不跨插件 import，谁在都能独立跑。
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from astrbot.api import logger

TAG = "[siblings]"

# 插件目录名 -> (中文名, 插件市场地址)
SIBLINGS: dict[str, tuple[str, str]] = {
    "astrbot_plugin_selfie": (
        "大肥鱼的自拍",
        "https://cloud.astrbot.app/plugin/xingluocheng/astrbot_plugin_selfie",
    ),
    "astrbot_plugin_pcagent": (
        "大肥鱼的电脑",
        "https://cloud.astrbot.app/plugin/xingluocheng/astrbot_plugin_pcagent",
    ),
    "astrbot_plugin_diary": (
        "大肥鱼的日记",
        "https://cloud.astrbot.app/plugin/xingluocheng/astrbot_plugin_diary",
    ),
    "astrbot_plugin_intimacy": (
        "大肥鱼的亲密度",
        "https://cloud.astrbot.app/plugin/xingluocheng/astrbot_plugin_intimacy",
    ),
    "astrbot_plugin_qzone_mood": (
        "大肥鱼的空间",
        "https://cloud.astrbot.app/plugin/xingluocheng/astrbot_plugin_qzone_mood",
    ),
    "astrbot_plugin_help": (
        "大肥鱼指令总览",
        "https://cloud.astrbot.app/plugin/xingluocheng/astrbot_plugin_help",
    ),
}

# 只提示一次用的标记文件（写在本插件自己的数据目录里；判定时六个目录都看一遍）
FLAG_NAME = ".xs_siblings_notice_v1"


def _plugins_dir() -> Path:
    """本文件在 data/plugins/<plugin>/ 下，返回 data/plugins。"""
    return Path(__file__).resolve().parent.parent


def _plugin_data_root() -> Path:
    """data/plugin_data，按本文件位置推（不依赖当前工作目录）。"""
    root = _plugins_dir().parent / "plugin_data"
    if root.is_dir():
        return root
    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

        return Path(get_astrbot_plugin_data_path())
    except Exception:
        return root


def _this_plugin_name() -> str:
    """本文件所在插件目录名，也就是 AstrBot 给这个插件分配的数据目录名。"""
    return Path(__file__).resolve().parent.name


def _flag_path() -> Path:
    """标记文件放在本插件自己的数据目录：data/plugin_data/<插件名>/"""
    return _plugin_data_root() / _this_plugin_name() / FLAG_NAME


def _any_flag_exists() -> bool:
    """六个插件里任意一份标记存在，都算已经提示过（整组只提示一次）。"""
    root = _plugin_data_root()
    names = set(SIBLINGS) | {_this_plugin_name()}
    for name in names:
        try:
            if (root / name / FLAG_NAME).exists():
                return True
        except OSError:
            continue
    return False


def installed_plugin_dirs() -> set[str]:
    """已经装上的插件目录名。"""
    names: set[str] = set()
    try:
        for p in _plugins_dir().iterdir():
            if p.is_dir() and not p.name.startswith("."):
                names.add(p.name)
    except OSError:
        pass
    return names


def missing_siblings() -> list[tuple[str, str, str]]:
    """还没装的关联插件：[(目录名, 中文名, 地址), ...]。"""
    installed = installed_plugin_dirs()
    out: list[tuple[str, str, str]] = []
    for name, (cn, url) in SIBLINGS.items():
        if any(i == name or i.startswith(name) for i in installed):
            continue
        out.append((name, cn, url))
    return out


def build_text(missing: list[tuple[str, str, str]]) -> str:
    lines = [f"本鲸这边还有 {len(missing)} 个关联插件没装："]
    for _, cn, url in missing:
        lines.append(f"· {cn} — {url}")
    return "\n".join(lines)


def _owner_id(context) -> str:
    try:
        cfg = context.get_config()
        admins = cfg.get("admins_id") or []
        if isinstance(admins, str):
            admins = [admins]
        for a in admins:
            s = str(a).strip()
            if s:
                return s
    except Exception:
        pass
    return ""


def _platform_ids(context) -> list[str]:
    ids: list[str] = []
    try:
        cfg = context.get_config()
        for p in cfg.get("platform") or []:
            if not isinstance(p, dict):
                continue
            if str(p.get("type", "")) != "aiocqhttp":
                continue
            if not p.get("enable", True):
                continue
            pid = str(p.get("id", "") or "")
            if pid and pid not in ids:
                ids.append(pid)
    except Exception:
        pass
    try:
        for p in context.platform_manager.platform_insts:
            pid = str(p.meta().id or "")
            if pid and pid not in ids:
                ids.append(pid)
    except Exception:
        pass
    return ids


async def _send_to_owner(context, text: str) -> bool:
    owner = _owner_id(context)
    if not owner:
        return False
    try:
        from astrbot.api.event import MessageChain
    except Exception as exc:
        logger.debug(f"{TAG} MessageChain 导入失败：{exc}")
        return False
    for pid in _platform_ids(context):
        umo = f"{pid}:FriendMessage:{owner}"
        try:
            ok = await context.send_message(umo, MessageChain().message(text))
            if ok:
                return True
        except Exception as exc:
            logger.debug(f"{TAG} 发送失败 {umo}: {exc}")
    return False


async def _run(context) -> None:
    try:
        flag = _flag_path()
        if _any_flag_exists():
            return
        missing = missing_siblings()
        if not missing:
            return
        try:
            flag.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(flag), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, b"pending")
            os.close(fd)
        except FileExistsError:
            return
        text = build_text(missing)
        for _ in range(40):
            try:
                if await _send_to_owner(context, text):
                    logger.info(f"{TAG} 已提示关联插件：缺 {len(missing)} 个")
                    return
            except Exception as exc:
                logger.debug(f"{TAG} 提示发送异常：{exc}")
            await asyncio.sleep(15)
        # 一直发不出去就撤掉标记，下次启动再试
        try:
            flag.unlink()
        except OSError:
            pass
    except Exception:
        logger.exception(f"{TAG} 关联插件提示任务失败")


def notice_once(context) -> None:
    """在插件的 initialize() 里调用；后台任务，不阻塞加载。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    try:
        asyncio.create_task(_run(context), name="xs_siblings_notice")
    except Exception as exc:
        logger.debug(f"{TAG} 任务创建失败：{exc}")
