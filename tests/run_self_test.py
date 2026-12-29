"""麦麦复读机自测脚本（mock ctx，不依赖真实 Host）。

覆盖：
- 复读判定（条数/人数/窗口/冷却/一次记忆）
- 直发内容一致性（发送原文而非归一化文本）
- 表情包复读（send.emoji 同款回发、缓存上限、开关与数据门槛）
- QQ原生表情复读（映射表反查、send.custom、失败降级、开关）
- planner 守卫注入（追加语义、TTL、会话匹配、按内容种类措辞）
- 过滤规则（命令、超长、忽略名单）
- /rp_stat 命令与工厂函数
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import pathlib
import re
import sys
import tempfile
import time
import traceback
from typing import Any

# 留空（MAIBOT_SDK_PATH=""）可让测试跑在当前解释器的 site-packages 版本上，
# 用于验证部署环境自带的 SDK（如 MaiBotOneKeyDesktop 的 2.8.0）是否兼容
SDK_PATH = os.environ.get("MAIBOT_SDK_PATH", r"D:\MaiBot\plugin\maibot-plugin-sdk-2.24.0")
PLUGIN_ROOT = os.environ.get("MAI_REPEATER_PLUGIN_ROOT", r"D:\workdoc\plugin")

for p in (SDK_PATH, PLUGIN_ROOT):
    if p and p not in sys.path:
        sys.path.insert(0, p)


class FakeLogger:
    def __init__(self) -> None:
        self.messages: list[tuple[int, str]] = []

    def log(self, level: int, msg: str) -> None:
        self.messages.append((level, msg))

    def debug(self, msg: str) -> None:
        self.log(logging.DEBUG, msg)

    def info(self, msg: str) -> None:
        self.log(logging.INFO, msg)

    def warning(self, msg: str) -> None:
        self.log(logging.WARNING, msg)

    def error(self, msg: str) -> None:
        self.log(logging.ERROR, msg)


class FakeSend:
    def __init__(self, result: bool = True, custom_result: bool | None = None) -> None:
        self.result = result
        # send.custom 单独控制返回值（模拟不支持 face 段的适配器）
        self.custom_result = result if custom_result is None else custom_result
        self.sent: list[dict[str, Any]] = []

    async def text(self, text: str, stream_id: str, **kwargs: Any) -> Any:
        self.sent.append({"text": text, "stream_id": stream_id})
        return self.result

    async def emoji(self, emoji_data: str, stream_id: str, **kwargs: Any) -> Any:
        self.sent.append({"emoji": emoji_data, "stream_id": stream_id})
        return self.result

    async def image(self, image_data: str, stream_id: str, **kwargs: Any) -> Any:
        self.sent.append({"image": image_data, "stream_id": stream_id})
        return self.result

    async def custom(self, custom_type: str, data: Any, stream_id: str, **kwargs: Any) -> Any:
        self.sent.append({"custom_type": custom_type, "data": data, "stream_id": stream_id})
        return self.custom_result


class FakeConfig:
    """mock ctx.config：按点分路径返回主程序配置值。"""

    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self.values = values or {}
        self.calls: list[str] = []

    async def get(self, key: str, default: Any = None) -> Any:
        self.calls.append(key)
        return self.values.get(key, default)


class FakeComponent:
    """mock ctx.component：list_loaded_plugins 返回已加载插件 id 列表。"""

    def __init__(self, plugins: list[str] | None = None) -> None:
        self.plugins = (
            plugins
            if plugins is not None
            else ["maibot-team.snowluma-adapter", "maibot-community.mai-repeater"]
        )

    async def list_loaded_plugins(self) -> dict[str, Any]:
        return {"success": True, "plugins": list(self.plugins)}


class FakeCtx:
    def __init__(
        self,
        send: FakeSend | None = None,
        config: FakeConfig | None = None,
        component: FakeComponent | None = None,
        data_dir: Any = None,
    ) -> None:
        import types

        self.logger = FakeLogger()
        self.send = send or FakeSend()
        self.config = config or FakeConfig()
        self.component = component or FakeComponent()
        if data_dir is not None:
            self.paths = types.SimpleNamespace(data_dir=data_dir)


def make_plugin(
    overrides: dict[str, Any] | None = None,
    bot_config: dict[str, Any] | None = None,
    data_dir: Any = None,
) -> tuple[Any, FakeCtx]:
    from Mai_repeater.config import RepeaterSettings
    from Mai_repeater.plugin import RepeaterPlugin

    cfg_data: dict[str, Any] = {
        "plugin": {"enabled": True},
        "repeat": {
            "enabled": True,
            "min_count": 3,
            "min_senders": 3,
            "window_seconds": 120.0,
            "max_text_length": 300,
            "cooldown_seconds": 90.0,
            "delay_min": 0.0,
            "delay_max": 0.0,
            "case_insensitive": False,
            "normalize_whitespace": True,
        },
        "once": {"repeated_memory_ttl": 300.0},
        "planner_guard": {"enabled": True, "pending_ttl": 180.0},
        "filter": {
            "ignored_user_ids": [],
            "bot_user_ids": [],
            "auto_exclude_self": True,
            "exclude_bot_names": True,
            "bot_names_extra": [],
            "exclude_non_text": True,
            "exclude_keywords": ["表情包", "[表情]", "[图片]", "[动画表情]", "[语音]", "[视频]", "[文件]"],
        },
        "sticker": {"enabled": True},
        "qq_face": {"enabled": True, "send_native": True},
        "cunzhi": {
            "enabled": False,  # 旧用例默认关寸止，避免互相干扰；寸止用例显式开启
            "threshold": 3,
            "mode": "text",
            "text": "你想加一吗？",
            "image": "",
            "window_seconds": 60.0,
            "cooldown_seconds": 60.0,
        },
        "debug": {"dump_message_structure": False, "verbose_log": False},
    }
    if overrides:
        for section, values in overrides.items():
            cfg_data.setdefault(section, {}).update(values)

    plugin = RepeaterPlugin()
    ctx = FakeCtx(config=FakeConfig(bot_config), data_dir=data_dir)
    plugin._set_context(ctx)
    plugin._plugin_config_instance = RepeaterSettings(**cfg_data)
    return plugin, ctx


def make_msg(stream: str, uid: str, text: str) -> dict[str, Any]:
    return {
        "message": {
            "message_info": {"user_info": {"user_id": uid}, "chat_id": stream},
            "processed_plain_text": text,
            # 真实 Hook 载荷必带组件列表；单文本组件与纯文本等价
            "raw_message": {"components": [{"type": "text", "data": text}]},
        }
    }


def make_media_msg(stream: str, uid: str, comp_type: str, text: str = "") -> dict[str, Any]:
    """构造带非文本组件的消息（如图片、表情包）。"""
    return {
        "message": {
            "message_info": {"user_info": {"user_id": uid}, "chat_id": stream},
            "processed_plain_text": text,
            "raw_message": {"components": [{"type": comp_type, "data": "AAABAA=="}]},
        }
    }


def make_emoji_msg(stream: str, uid: str, binary_hash: str, b64: str = "AAABAA==") -> dict[str, Any]:
    """构造 Hook 载荷形态的纯表情包消息（emoji 组件带 hash + base64）。"""
    return {
        "message": {
            "message_info": {"user_info": {"user_id": uid}, "chat_id": stream},
            "processed_plain_text": "[表情包]",
            "raw_message": {
                "components": [
                    {"type": "emoji", "data": "[表情包]", "hash": binary_hash, "binary_data_base64": b64}
                ]
            },
        }
    }


def make_multi_comp_msg(stream: str, uid: str, text: str, comps: list[dict[str, Any]]) -> dict[str, Any]:
    """构造多组件混合消息。"""
    return {
        "message": {
            "message_info": {"user_info": {"user_id": uid}, "chat_id": stream},
            "processed_plain_text": text,
            "raw_message": {"components": comps},
        }
    }


async def feed(plugin: Any, stream: str, uid: str, text: str) -> None:
    await plugin.on_message(**make_msg(stream, uid, text))
    await asyncio.sleep(0.02)


async def feed_emoji(plugin: Any, stream: str, uid: str, binary_hash: str, b64: str = "AAABAA==") -> None:
    await plugin.on_message(**make_emoji_msg(stream, uid, binary_hash, b64))
    await asyncio.sleep(0.02)


def check(cond: bool, label: str) -> None:
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {label}")
    if not cond:
        raise AssertionError(label)


async def case_trigger_and_content() -> None:
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s1", uid, "哈哈哈哈哈")
    check(len(ctx.send.sent) == 1, "3人3条 → 触发且仅触发一次")
    check(ctx.send.sent[0]["text"] == "哈哈哈哈哈", "复读内容与原文完全一致")
    check(ctx.send.sent[0]["stream_id"] == "s1", "发送到正确会话")

    # 第4/5条同文本：一次记忆，不再触发（需求1）
    await feed(p, "s1", "u4", "哈哈哈哈哈")
    await feed(p, "s1", "u5", "哈哈哈哈哈")
    check(len(ctx.send.sent) == 1, "同一句话后续复读潮不再跟（一次记忆）")


async def case_not_enough() -> None:
    p, ctx = make_plugin()
    await feed(p, "s2", "u1", "想要")
    await feed(p, "s2", "u2", "想要")
    check(len(ctx.send.sent) == 0, "只有2条 → 不触发")

    p, ctx = make_plugin()
    await feed(p, "s3", "u1", "想要")
    await feed(p, "s3", "u1", "想要")
    await feed(p, "s3", "u1", "想要")
    check(len(ctx.send.sent) == 0, "3条但同一人 → 不触发（人数不足）")


async def case_memory_ttl_expiry() -> None:
    p, ctx = make_plugin({"once": {"repeated_memory_ttl": 50.0}})
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s4", uid, "冲！")
    check(len(ctx.send.sent) == 1, "TTL 内第一波触发")
    # 伪造记忆过期（记忆 key 带 kind 前缀：text:<归一化文本>）
    norm = p._normalize("冲！")
    p._repeated["s4"][f"text:{norm}"] = time.time() - 100.0
    p._cooldown_until["s4"] = 0.0
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s4", uid, "冲！")
    check(len(ctx.send.sent) == 2, "记忆过期后新的一波可再次触发")


async def case_cooldown_blocks_other_text() -> None:
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s5", uid, "第一句")
    check(len(ctx.send.sent) == 1, "第一波触发")
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s5", uid, "第二句")
    check(len(ctx.send.sent) == 1, "冷却期内新文本凑齐阈值 → 不触发")
    p._cooldown_until["s5"] = 0.0
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s5", uid, "第二句")
    check(len(ctx.send.sent) == 2, "冷却过后新文本可触发")


async def case_filters() -> None:
    # 命令消息不参与
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s6", uid, "/help")
    check(len(ctx.send.sent) == 0, "命令消息（/开头）不参与复读")

    # 超长文本不参与
    p, ctx = make_plugin()
    long_text = "超" * 301
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s7", uid, long_text)
    check(len(ctx.send.sent) == 0, "超长文本不参与复读")

    # 忽略名单不参与
    p, ctx = make_plugin({"filter": {"ignored_user_ids": ["bot1"]}})
    await feed(p, "s8", "bot1", "别学我")
    await feed(p, "s8", "u2", "别学我")
    await feed(p, "s8", "u3", "别学我")
    check(len(ctx.send.sent) == 0, "忽略名单内的发送人不计数不触发")


async def case_exclude_media() -> None:
    """表情包 / 非文本消息不参与复读。"""
    # 1. 表情包文本占位（MaiBot 会把表情包文本化成「[表情包：xxx]」）
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s20", uid, "[表情包：猫猫大笑]")
    check(len(ctx.send.sent) == 0, "表情包文本占位不参与复读")

    # 2. image 组件消息
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await p.on_message(**make_media_msg("s21", uid, "image", "同一张图"))
        await asyncio.sleep(0.02)
    check(len(ctx.send.sent) == 0, "image 组件消息不参与复读")

    # 3. emoji 组件消息
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await p.on_message(**make_media_msg("s22", uid, "emoji", "同一个表情"))
        await asyncio.sleep(0.02)
    check(len(ctx.send.sent) == 0, "emoji 组件消息不参与复读")

    # 4. 自定义排除关键词
    p, ctx = make_plugin({"filter": {"exclude_keywords": ["不许复读"]}})
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s23", uid, "这句不许复读哦")
    check(len(ctx.send.sent) == 0, "自定义排除关键词生效")

    # 5. 关掉两道保险后恢复复读（证明是配置在起作用，而非硬编码）
    p, ctx = make_plugin({"filter": {"exclude_non_text": False, "exclude_keywords": []}})
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s24", uid, "[表情包：猫猫大笑]")
    check(len(ctx.send.sent) == 1, "关闭排除配置后照常复读")

    # 6. 普通文本回归
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s25", uid, "正常文字")
    check(len(ctx.send.sent) == 1, "普通文本不受排除影响")


async def case_normalize() -> None:
    p, ctx = make_plugin()
    await feed(p, "s9", "u1", "哈哈  哈哈")
    await feed(p, "s9", "u2", "哈哈 哈哈 ")
    await feed(p, "s9", "u3", " 哈哈 哈哈")
    check(len(ctx.send.sent) == 1, "空白归一化后视为同一句话")
    check(ctx.send.sent and ctx.send.sent[0]["text"] == " 哈哈 哈哈", "复读发送最后一条的原文（非归一化文本）")


async def case_planner_guard_once() -> None:
    """守卫语义：复读后只注入一次，注入即消费，不持续干扰 planner。"""
    p, ctx = make_plugin()
    base_prompt = "已有的人格提示"
    kwargs: dict[str, Any] = {
        "task_name": "planner",
        "extra_prompt": base_prompt,
        "reply_tool_args": {"chat_id": "s10"},
    }
    result = await p.guard_planner(**kwargs)
    check(result["action"] == "continue", "无待注入提示时放行")
    check(result["modified_kwargs"]["extra_prompt"] == base_prompt, "无待注入提示时不注入")

    # 触发一次复读 → 产生一条待注入提示
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s10", uid, "一起来复读")
    check(len(ctx.send.sent) == 1, "复读已触发")
    check("s10" in p._pending_note, "复读后生成待注入提示")

    # 第一次 planner 请求 → 注入
    kwargs2: dict[str, Any] = {
        "task_name": "planner",
        "extra_prompt": base_prompt,
        "reply_tool_args": {"chat_id": "s10"},
    }
    result2 = await p.guard_planner(**kwargs2)
    injected = result2["modified_kwargs"]["extra_prompt"]
    check(injected.startswith(base_prompt), "注入为追加语义，不覆盖原有 extra_prompt")
    check("刚才跟风复读过一次" in injected, "提示内容告知 planner 已复读过（需求2）")
    check("一起来复读" in injected, "提示包含复读原文预览")
    check("按正常聊天继续" in injected, "提示措辞不压制后续发言意愿")
    check("s10" not in p._pending_note, "注入后立即消费（pending 已清空）")

    # 后续 planner 请求 → 不再注入（关键：不持续注入）
    kwargs3: dict[str, Any] = {
        "task_name": "planner",
        "extra_prompt": base_prompt,
        "reply_tool_args": {"chat_id": "s10"},
    }
    result3 = await p.guard_planner(**kwargs3)
    check(result3["modified_kwargs"]["extra_prompt"] == base_prompt, "第二次 planner 请求不再注入（只注入一次）")


async def case_planner_guard_edge() -> None:
    """守卫边界：会话隔离、pending 过期、无会话标识兜底。"""
    p, ctx = make_plugin({"planner_guard": {"pending_ttl": 60.0}})
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s11", uid, "边界测试")
    check("s11" in p._pending_note, "复读后存在待注入提示")

    # 其他会话的 planner 请求 → 不注入，也不消费 s11 的 pending
    result = await p.guard_planner(extra_prompt="x", reply_tool_args={"chat_id": "s_other"})
    check(result["modified_kwargs"]["extra_prompt"] == "x", "其他会话不受影响")
    check("s11" in p._pending_note, "其他会话的请求不会消费本会话的待注入提示")

    # pending 过期 → 作废不注入
    p._pending_note["s11"]["ts"] = time.time() - 120.0
    result2 = await p.guard_planner(extra_prompt="y", reply_tool_args={"chat_id": "s11"})
    check(result2["modified_kwargs"]["extra_prompt"] == "y", "待注入提示过期后不再注入")
    check("s11" not in p._pending_note, "过期提示已清理")

    # 无会话标识 → 兜底注入一次
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s12", uid, "兜底测试")
    p._cooldown_until["s12"] = 0.0
    result3 = await p.guard_planner(extra_prompt="z", task_name="planner")
    check("刚才跟风复读过一次" in result3["modified_kwargs"]["extra_prompt"], "kwargs 无会话标识时用最近记录兜底注入一次")
    check(not p._pending_note, "兜底注入后所有 pending 已消费")


async def case_planner_guard_items() -> None:
    """新版主程序（MaiBot 1.2.5+）的 Context Items 注入路径。"""

    def make_items(*, with_system: bool = True) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if with_system:
            items.append(
                {
                    "item_type": "SystemMessageItem",
                    "meta": {"item_id": "sys-1", "logical_turn_id": None, "timestamp": "2026-09-16T00:00:00+08:00"},
                    "parts": [{"type": "text", "text": "原有的系统提示"}],
                }
            )
        items.append(
            {
                "item_type": "UserMessageItem",
                "meta": {"item_id": "u-1", "logical_turn_id": None, "timestamp": "2026-09-16T00:00:01+08:00"},
                "parts": [{"type": "text", "text": "群友消息"}],
            }
        )
        return items

    def item_text(item: dict[str, Any]) -> str:
        return "".join(
            part.get("text", "")
            for part in item.get("parts", [])
            if isinstance(part, dict) and part.get("type") == "text"
        )

    # 1. 追加到已有 SystemMessageItem
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s30", uid, "新版注入测试")
    result = await p.guard_planner(
        items=make_items(), item_schema_version=1, session_id="s30", tool_definitions=[]
    )
    mod = result["modified_kwargs"]
    sys_text = item_text(mod["items"][0])
    check("刚才跟风复读过一次" in sys_text, "新版：提示注入到 SystemMessageItem")
    check("原有的系统提示" in sys_text, "新版：追加不覆盖原有 system 内容")
    check(len(mod["items"]) == 2, "新版：追加到已有 system，不新增 item")
    check("s30" not in p._pending_note, "新版：注入成功即消费")

    # 2. 第二次请求不再注入
    result2 = await p.guard_planner(items=make_items(), item_schema_version=1, session_id="s30")
    check(
        "刚才跟风复读过一次" not in item_text(result2["modified_kwargs"]["items"][0]),
        "新版：只注入一次",
    )

    # 3. 没有 system item 时插入新 item（meta 必须合法，否则主程序反序列化抛错）
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s31", uid, "无系统项场景")
    result3 = await p.guard_planner(
        items=make_items(with_system=False), item_schema_version=1, session_id="s31"
    )
    mod3 = result3["modified_kwargs"]
    check(len(mod3["items"]) == 2, "无 system item 时插入一条新 item")
    new_item = mod3["items"][0]
    check(new_item.get("item_type") == "SystemMessageItem", "新 item 类型为 SystemMessageItem")
    meta = new_item.get("meta") or {}
    check(
        bool(meta.get("item_id")) and "logical_turn_id" in meta and bool(meta.get("timestamp")),
        "新 item 的 meta 含 item_id/logical_turn_id/timestamp",
    )

    # 4. 无可注入目标时不消费，补注入成功后才消费
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s32", uid, "兜底不消费")
    await p.guard_planner(task_name="planner")
    check("s32" in p._pending_note, "既无 items 也无 extra_prompt 时不消费（保留待下次）")
    await p.guard_planner(items=make_items(), item_schema_version=1, session_id="s32")
    check("s32" not in p._pending_note, "补注入成功后消费")


async def case_self_and_name_filter() -> None:
    """功能①：不复读自己说的话；功能②：文本含机器人称呼时不复读。"""

    # 1. 主程序配置里的机器人账号不参与计数
    p, ctx = make_plugin(bot_config={"bot.qq_account": "10001", "bot.nickname": "麦麦"})
    await p.on_load()
    check("10001" in p._self_ids, "on_load 从 ctx.config 读到机器人账号")
    check(p._bot_names == ["麦麦"], "on_load 从 ctx.config 读到机器人昵称")
    await feed(p, "s40", "u1", "复读我")
    await feed(p, "s40", "u2", "复读我")
    await feed(p, "s40", "10001", "复读我")
    check(len(ctx.send.sent) == 0, "机器人自己发的消息不计数（只剩 2 个真人，不触发）")

    # 2. 消息自带账号标识与发送者相同 → 视为自己
    p, ctx = make_plugin(bot_config={"bot.qq_account": "", "bot.nickname": "麦麦"})
    await p.on_load()
    await feed(p, "s41", "u1", "自己消息测试")
    await feed(p, "s41", "u2", "自己消息测试")
    self_msg = make_msg("s41", "u3", "自己消息测试")
    self_msg["message"]["account_id"] = "u3"
    await p.on_message(**self_msg)
    await asyncio.sleep(0.02)
    check(len(ctx.send.sent) == 0, "account_id 与发送者相同视为自己，不计数")

    # 3. 文本含昵称 → 不复读
    p, ctx = make_plugin(bot_config={"bot.nickname": "麦麦"})
    await p.on_load()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s42", uid, "麦麦快来复读")
    check(len(ctx.send.sent) == 0, "文本含机器人昵称时不复读")

    # 4. 别名与额外称呼
    p, ctx = make_plugin(bot_config={"bot.nickname": "麦麦", "bot.alias_names": ["小麦"]})
    await p.on_load()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s43", uid, "小麦你说话")
    check(len(ctx.send.sent) == 0, "文本含机器人别名时不复读")

    p, ctx = make_plugin(
        bot_config={"bot.nickname": "麦麦"},
        overrides={"filter": {"bot_names_extra": ["麦子"]}},
    )
    await p.on_load()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s44", uid, "麦子在这吗")
    check(len(ctx.send.sent) == 0, "filter.bot_names_extra 额外称呼生效")

    # 5. 关闭两个开关 → 恢复原行为
    p, ctx = make_plugin(
        bot_config={"bot.qq_account": "10001", "bot.nickname": "麦麦"},
        overrides={"filter": {"auto_exclude_self": False, "exclude_bot_names": False}},
    )
    await p.on_load()
    check(not p._self_ids and not p._bot_names, "关闭开关后不加载身份缓存")
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s45", uid, "麦麦复读我")
    check(len(ctx.send.sent) == 1, "关闭开关后照常复读")

    # 6. 普通文本回归
    p, ctx = make_plugin(bot_config={"bot.nickname": "麦麦"})
    await p.on_load()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s46", uid, "普通聊天内容")
    check(len(ctx.send.sent) == 1, "普通文本不受影响")


async def case_manifest_capabilities() -> None:
    """静态校验：plugin.py 用到的 ctx 能力都已在 manifest 的 capabilities 声明。

    漏声明时主程序会拒绝该调用，插件"能加载但功能是摆设"（技能陷阱 8）。
    """
    import inspect

    from Mai_repeater import plugin as plugin_mod

    src = inspect.getsource(plugin_mod)
    used = {
        (cap, method)
        for cap, method in re.findall(r"ctx\.(\w+)\.(\w+)", src)
        if cap not in {"logger", "paths"}  # 非能力对象
    }
    manifest_path = pathlib.Path(inspect.getfile(plugin_mod)).parent / "_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    declared = set(manifest.get("capabilities") or [])

    missing = sorted(f"{cap}.{method}" for cap, method in used if f"{cap}.{method}" not in declared)
    check(not missing, f"plugin.py 用到的能力都已在 manifest 声明（缺失: {missing}）")
    check(bool(declared), "manifest capabilities 非空")


async def case_disabled() -> None:
    p, ctx = make_plugin({"plugin": {"enabled": False}})
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s11", uid, "禁用测试")
    check(len(ctx.send.sent) == 0, "插件禁用时不检测不复读")
    result = await p.guard_planner(extra_prompt="keep")
    check(result["modified_kwargs"]["extra_prompt"] == "keep", "插件禁用时守卫不注入")


async def case_lifecycle() -> None:
    """生命周期回调必须能真实跑通（曾漏测导致 on_load 里的字段改名残留未被发现）。"""
    p, ctx = make_plugin()
    await p.on_load()
    await p.on_unload()
    await p.on_config_update(scope="self", config_data={}, version="1.0.0")
    logs = " ".join(m for _, m in ctx.logger.messages)
    check("已加载" in logs, "on_load 正常执行并输出配置摘要")
    check("只注入一次" in logs, "on_load 摘要含 planner 守卫信息（字段名与配置模型一致）")
    check("已卸载" in logs, "on_unload 正常执行")
    check("配置已热更新" in logs, "on_config_update(self) 正常执行")


async def case_config_field_consistency() -> None:
    """静态校验：plugin.py 引用的配置字段必须在配置模型中存在（防字段改名残留）。"""
    import Mai_repeater
    from Mai_repeater.config import RepeaterSettings

    src = (pathlib.Path(Mai_repeater.__file__).parent / "plugin.py").read_text(encoding="utf-8")
    sections = {
        name: set(info.annotation.model_fields.keys())
        for name, info in RepeaterSettings.model_fields.items()
        if hasattr(info.annotation, "model_fields")
    }
    used = set(re.findall(r"(?:self\.config|c)\.(\w+)\.(\w+)", src))
    missing = sorted(f"{sec}.{fld}" for sec, fld in used if sec in sections and fld not in sections[sec])
    check(not missing, f"plugin.py 引用的配置字段均存在（缺失: {missing}）")


async def case_sticker_repeat() -> None:
    """表情包复读：同 hash 表情凑齐阈值 → send.emoji 回发同款；缓存有上限。"""
    from Mai_repeater.plugin import _STICKER_CACHE_MAX_ENTRIES

    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed_emoji(p, "s50", uid, "hashAAA")
    emoji_sends = [s for s in ctx.send.sent if "emoji" in s]
    check(len(emoji_sends) == 1, "表情包复读潮触发且仅一次")
    check(emoji_sends[0]["emoji"] == "AAABAA==", "send.emoji 回发缓存中的原图 base64")
    check(emoji_sends[0]["stream_id"] == "s50", "表情包复读发送到正确会话")
    check("hashAAA" in p._sticker_cache, "表情包图片数据已入缓存")

    # 一次记忆：记忆期内同 hash 再来一波不跟
    for uid in ("u4", "u5", "u6"):
        await feed_emoji(p, "s50", uid, "hashAAA")
    emoji_sends = [s for s in ctx.send.sent if "emoji" in s]
    check(len(emoji_sends) == 1, "同一张表情包记忆期内不再跟")

    # 冷却跨内容种类共享：冷却期内新表情包不触发
    for uid in ("u1", "u2", "u3"):
        await feed_emoji(p, "s50", uid, "hashBBB")
    emoji_sends = [s for s in ctx.send.sent if "emoji" in s]
    check(len(emoji_sends) == 1, "冷却期内新表情包不触发（冷却跨种类共享）")

    # rp_stat 展示表情包种类标签
    ok, _, _ = await p.cmd_stat(text="/rp_stat", stream_id="s50")
    check(ok and "最近复读（表情包）" in ctx.send.sent[-1]["text"], "/rp_stat 展示表情包种类标签")

    # 缓存容量上限：塞入超限数量后条目数不超过上限，最旧的被挤掉
    for i in range(_STICKER_CACHE_MAX_ENTRIES + 5):
        p._cache_sticker(f"hash{i:03d}", "QQ==")
    check(len(p._sticker_cache) <= _STICKER_CACHE_MAX_ENTRIES, "表情包缓存数量上限生效")
    check("hash000" not in p._sticker_cache, "超限时挤掉最旧的缓存条目")


async def case_sticker_gates() -> None:
    """表情包复读的开关与数据完整性门槛。"""
    # 关闭功能 → 表情包不参与（与旧版行为一致）
    p, ctx = make_plugin({"sticker": {"enabled": False}})
    for uid in ("u1", "u2", "u3"):
        await feed_emoji(p, "s51", uid, "hashOFF")
    check(len(ctx.send.sent) == 0, "表情包复读关闭时不跟发")

    # 缺少 base64（超限未入库等场景）→ 跳过
    p, ctx = make_plugin()
    await p.on_message(**make_emoji_msg("s52", "u1", "hashNOB64", b64=""))
    await p.on_message(**make_emoji_msg("s52", "u2", "hashNOB64", b64=""))
    await p.on_message(**make_emoji_msg("s52", "u3", "hashNOB64", b64=""))
    await asyncio.sleep(0.02)
    check(len(ctx.send.sent) == 0, "缺少图片数据的表情包不参与")

    # 文字+表情混合消息 → 走文字通道，被非文本排除，不触发
    p, ctx = make_plugin()
    comps = [
        {"type": "text", "data": "哈哈"},
        {"type": "emoji", "data": "[表情包]", "hash": "hashMIX", "binary_data_base64": "QQ=="},
    ]
    for uid in ("u1", "u2", "u3"):
        await p.on_message(**make_multi_comp_msg("s53", uid, "哈哈[表情包]", comps))
        await asyncio.sleep(0.02)
    check(len(ctx.send.sent) == 0, "文字+表情混合消息不触发复读")

    # send.emoji 发送失败 → 直接不跟发，不做文字降级
    p, ctx = make_plugin()
    ctx.send.result = False
    for uid in ("u1", "u2", "u3"):
        await feed_emoji(p, "s54", uid, "hashFAIL")
    check(len([s for s in ctx.send.sent if "emoji" in s]) == 1, "send.emoji 失败前确实尝试过发送")
    check(len([s for s in ctx.send.sent if "text" in s]) == 0, "send.emoji 失败后直接不跟发（无文字降级）")
    check("s54" not in p._pending_note, "发送失败不向 planner 注入提示")


async def case_sticker_new_host_payload() -> None:
    """模拟主程序 1.5+：after_process 不带图片二进制，字节由 before_process 预存。

    真实载荷特征（已对照 1.5.0 主程序源码核实）：
    - before_process：raw_message 为裸列表，emoji 组件含 hash + binary_data_base64
    - after_process：序列化时 include_binary_data=False，emoji 组件只有 type/data/hash
    """
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await p.on_message_before(
            message={
                "message_info": {"user_info": {"user_id": uid}, "chat_id": "s70"},
                "raw_message": [
                    {"type": "emoji", "data": "", "hash": "hashNew", "binary_data_base64": "ORIGIN=="}
                ],
            }
        )
        await p.on_message(
            message={
                "message_info": {"user_info": {"user_id": uid}, "chat_id": "s70"},
                "processed_plain_text": "[表情包: 猫]",
                "raw_message": [{"type": "emoji", "data": "[表情包: 猫]", "hash": "hashNew"}],
            }
        )
        await asyncio.sleep(0.02)

    emoji_sends = [s for s in ctx.send.sent if "emoji" in s]
    check(len(emoji_sends) == 1, "新主程序（after_process 无 base64）下表情包仍能复读")
    check(emoji_sends and emoji_sends[0]["emoji"] == "ORIGIN==", "回发的图来自 before_process 预存缓存")

    # 缓存未命中 + after_process 无 base64 → 跳过（不误发）
    p2, ctx2 = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await p2.on_message(
            message={
                "message_info": {"user_info": {"user_id": uid}, "chat_id": "s71"},
                "processed_plain_text": "[表情包: 猫]",
                "raw_message": [{"type": "emoji", "data": "[表情包: 猫]", "hash": "hashMissing"}],
            }
        )
        await asyncio.sleep(0.02)
    check(
        len([s for s in ctx2.send.sent if "emoji" in s]) == 0,
        "缓存未命中且 after_process 无 base64 时不误发",
    )

    # 关闭表情包复读时 before_process 不缓存
    p3, ctx3 = make_plugin({"sticker": {"enabled": False}})
    await p3.on_message_before(
        message={
            "message_info": {"user_info": {"user_id": "u1"}, "chat_id": "s72"},
            "raw_message": [{"type": "emoji", "data": "", "hash": "hashOff", "binary_data_base64": "X"}],
        }
    )
    check("hashOff" not in p3._sticker_cache, "表情包功能关闭时 before_process 不做图片缓存")


async def case_cunzhi() -> None:
    """复读寸止：超阈值打断、寸止优先于复读、文字/图片模式、数据目录图片。"""

    def text_sent(ctx: FakeCtx) -> list[str]:
        return [s["text"] for s in ctx.send.sent if "text" in s]

    # 1. 文字模式 + 寸止优先（即使普通复读开着，超阈值也打断而不是跟读）
    p, ctx = make_plugin({"cunzhi": {"enabled": True, "threshold": 3}})
    for i, uid in enumerate(("u1", "u2", "u3")):
        await feed(p, "cz1", uid, "加一")
    check(text_sent(ctx) == ["加一"], "前 3 条时普通复读先跟读一次")
    await feed(p, "cz1", "u4", "加一")
    check(text_sent(ctx) == ["加一", "你想加一吗？"], "第 4 条（>3）触发寸止，不再跟读第 4 次")
    for uid in ("u5", "u6"):
        await feed(p, "cz1", uid, "加一")
    check(text_sent(ctx) == ["加一", "你想加一吗？"], "寸止冷却期内刷屏被抑制（不发寸止也不复读）")

    # 2. 阈值严格大于语义（threshold=1 → 第 2 条触发）
    p, ctx = make_plugin({"cunzhi": {"enabled": True, "threshold": 1}})
    await feed(p, "cz2", "u1", "单人也寸止")
    check(text_sent(ctx) == [], "第 1 条不触发（不超过阈值 1）")
    await feed(p, "cz2", "u2", "单人也寸止")
    check(text_sent(ctx) == ["你想加一吗？"], "第 2 条（>1）立即寸止，不要求不同人数")

    # 3. 寸止关闭 → 只走普通复读
    p, ctx = make_plugin({"cunzhi": {"enabled": False}})
    for i in range(6):
        await feed(p, "cz3", f"u{i}", "普通复读")
    check(text_sent(ctx) == ["普通复读"], "寸止关闭时只正常复读一次，不出现寸止台词")

    # 4. 自定义台词
    p, ctx = make_plugin({"cunzhi": {"enabled": True, "threshold": 1, "text": "别刷了"}})
    await feed(p, "cz4", "u1", "刷屏")
    await feed(p, "cz4", "u2", "刷屏")
    check(text_sent(ctx)[-1] == "别刷了", "发送用户设定的自定义台词")

    # 5. 图片模式（默认内置图）且寸止优先于表情包复读
    p, ctx = make_plugin({"cunzhi": {"enabled": True, "threshold": 2, "mode": "image"}})
    for uid in ("u1", "u2"):
        await feed_emoji(p, "cz5", uid, "sameHash")
    check(len([s for s in ctx.send.sent if "emoji" in s]) == 0, "2 条表情包未达复读阈值且未达寸止阈值")
    await feed_emoji(p, "cz5", "u3", "sameHash")
    img_sends = [s for s in ctx.send.sent if "image" in s]
    check(len(img_sends) == 1, "第 3 条表情包（>2）触发寸止图片，不再走 emoji 跟读")
    check(len([s for s in ctx.send.sent if "emoji" in s]) == 0, "寸止图片模式下不发 emoji 复读")
    builtin_bytes = p._builtin_cunzhi_image().read_bytes()
    check(bool(img_sends) and img_sends[0]["image"] == base64.b64encode(builtin_bytes).decode("ascii"), "发送的是内置默认图（与包内图片一致）")

    # 6. 数据目录初始化：on_load 自动释放默认图 + 支持相对路径自定义图片
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="cunzhi_test_"))
    p, ctx = make_plugin(
        {"cunzhi": {"enabled": True, "threshold": 0, "mode": "image", "image": "custom.jpg"}},
        data_dir=tmpdir,
    )
    await p.on_load()
    check((tmpdir / "cunzhi_default.jpg").is_file(), "on_load 自动把默认图复制到插件数据目录")
    custom_bytes = b"\xff\xd8\xffcustom-image-bytes"
    (tmpdir / "custom.jpg").write_bytes(custom_bytes)
    await feed(p, "cz6", "u1", "测试图片")
    img_sends = [s for s in ctx.send.sent if "image" in s]
    check(len(img_sends) == 1 and base64.b64decode(img_sends[0]["image"]) == custom_bytes, "image 填相对路径时读取数据目录内的指定图片")

    # 7. 默认图替换即生效（image 留空时优先用数据目录里的图）
    p, ctx = make_plugin(
        {"cunzhi": {"enabled": True, "threshold": 0, "mode": "image", "image": ""}},
        data_dir=tmpdir,
    )
    replaced = b"\xff\xd8\xffreplaced-by-user"
    (tmpdir / "cunzhi_default.jpg").write_bytes(replaced)
    await feed(p, "cz7", "u1", "换图测试")
    img_sends = [s for s in ctx.send.sent if "image" in s]
    check(len(img_sends) == 1 and base64.b64decode(img_sends[0]["image"]) == replaced, "image 留空时优先用数据目录默认图（替换文件即换图）")

    # 8. 图片不存在时不降级发文字
    p, ctx = make_plugin({"cunzhi": {"enabled": True, "threshold": 0, "mode": "image", "image": "missing_12345.png"}})
    await feed(p, "cz8", "u1", "不存在的图")
    check(len(ctx.send.sent) == 0, "寸止图片不存在时不发送（也不退化为文字）")


    # 9. 只寸止不复读（repeat.enabled=False, cunzhi.enabled=True）
    p, ctx = make_plugin({"repeat": {"enabled": False}, "cunzhi": {"enabled": True, "threshold": 3}})
    for uid in ("u1", "u2", "u3"):
        await feed(p, "cz9", uid, "纯寸止测试")
    check(text_sent(ctx) == [], "只寸止模式：前 3 条一条都不发（不做普通复读）")
    await feed(p, "cz9", "u4", "纯寸止测试")
    check(text_sent(ctx) == ["你想加一吗？"], "只寸止模式：第 4 条超阈值只发寸止")

    # 10. 只寸止模式对表情包同样抑制跟读
    p, ctx = make_plugin({"repeat": {"enabled": False}, "cunzhi": {"enabled": True, "threshold": 2}})
    for uid in ("u1", "u2"):
        await feed_emoji(p, "cz10", uid, "stHash")
    check(len(ctx.send.sent) == 0, "只寸止模式：表情包在阈值内也不跟发 emoji")
    await feed_emoji(p, "cz10", "u3", "stHash")
    check(text_sent(ctx) == ["你想加一吗？"], "只寸止模式：表情包超阈值触发寸止台词")
    check(len([s for s in ctx.send.sent if "emoji" in s]) == 0, "只寸止模式：全程不发 emoji 复读")

    # 11. 两个开关都关闭 → 完全静默
    p, ctx = make_plugin({"repeat": {"enabled": False}, "cunzhi": {"enabled": False}})
    for i in range(6):
        await feed(p, "cz11", f"u{i}", "无人理会")
    check(len(ctx.send.sent) == 0, "普通复读和寸止都关闭时完全静默")

    # 12. 只开普通复读、关闭寸止 → 只正常复读
    p, ctx = make_plugin({"repeat": {"enabled": True}, "cunzhi": {"enabled": False}})
    for i in range(5):
        await feed(p, "cz12", f"u{i}", "只复读")
    check(text_sent(ctx) == ["只复读"], "只开普通复读时按原有规则跟读")


async def case_face_repeat() -> None:
    """QQ原生表情复读：映射表反查 + send.custom(face) + 失败降级 + 开关。"""
    from Mai_repeater.qq_face_data import QQ_FACE_IDS_BY_NAME

    face_id = QQ_FACE_IDS_BY_NAME.get("微笑")
    check(bool(face_id), "内置映射表包含「微笑」")

    # 1. 三个不同人发 [微笑] → send.custom("face", id)
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s60", uid, "[微笑]")
    custom_sends = [s for s in ctx.send.sent if "custom_type" in s]
    check(len(custom_sends) == 1, "QQ表情复读潮触发且仅一次")
    check(custom_sends[0]["custom_type"] == "face", "通过 send.custom 发送 face 段")
    check(custom_sends[0]["data"] == face_id, "face_id 来自内置映射表")

    # 2. 原生发送失败（适配器不支持）→ 直接不跟发，不做文字降级
    p, ctx = make_plugin()
    ctx.send.custom_result = False
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s61", uid, "[微笑]")
    check(len([s for s in ctx.send.sent if "custom_type" in s]) == 1, "失败前确实尝试过 face 段发送")
    check(len([s for s in ctx.send.sent if "text" in s]) == 0, "send.custom 失败后直接不跟发（无文字降级）")
    check("s61" not in p._pending_note, "发送失败不向 planner 注入提示")

    # 3. send_native=False → 直接文本复读
    p, ctx = make_plugin({"qq_face": {"send_native": False}})
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s62", uid, "[微笑]")
    check(len(ctx.send.sent) == 1, "send_native 关闭时按文本复读")
    check(ctx.send.sent[0].get("text") == "[微笑]", "send_native 关闭时发出占位文本")

    # 4. qq_face.enabled=False → 完全走文字通道（旧版行为）
    p, ctx = make_plugin({"qq_face": {"enabled": False}})
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s63", uid, "[微笑]")
    check(len(ctx.send.sent) == 1, "QQ表情功能关闭时按普通文本复读")
    check(ctx.send.sent[0].get("text") == "[微笑]", "关闭后发出的是字面文本")

    # 5. 不在映射表中的方括号文本 → 按普通文本处理
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s64", uid, "[不在表里的词]")
    check(len(ctx.send.sent) == 1, "未知方括号文本按普通文本复读")
    check("custom_type" not in ctx.send.sent[0], "未知方括号文本不发送 face 段")

    # 6. 非完整方括号文本（夹带文字）不受表情识别影响
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed(p, "s65", uid, "[微笑]哈哈")
    check(len(ctx.send.sent) == 1, "夹带文字的表情文本按普通文本复读")
    check(ctx.send.sent[0].get("text") == "[微笑]哈哈", "普通文本复读发送原文")


async def case_planner_guard_sticker() -> None:
    """表情包复读后的 planner 提示按内容种类措辞。"""
    p, ctx = make_plugin()
    for uid in ("u1", "u2", "u3"):
        await feed_emoji(p, "s70", uid, "hashNOTE")
    check("s70" in p._pending_note, "表情包复读后生成待注入提示")
    result = await p.guard_planner(extra_prompt="base", reply_tool_args={"chat_id": "s70"})
    injected = result["modified_kwargs"]["extra_prompt"]
    check("跟发了一张表情包" in injected, "表情包复读提示按表情包措辞")
    check("按正常聊天继续" in injected, "表情包提示措辞不压制发言意愿")
    check("s70" not in p._pending_note, "表情包提示注入后消费")


async def case_face_adapter_probe() -> None:
    """加载时探测 snowluma-adapter，缺失时输出提醒（仅提醒，不拦截）。"""
    p, ctx = make_plugin()
    ctx.component = FakeComponent(plugins=["some-other-adapter"])
    await p.on_load()
    logs = " ".join(m for _, m in ctx.logger.messages)
    check("snowluma-adapter" in logs, "未检测到 snowluma-adapter 时输出适配提醒")

    p, ctx = make_plugin()
    await p.on_load()
    logs = " ".join(m for _, m in ctx.logger.messages)
    check("未检测到" not in logs, "检测到 snowluma-adapter 时不提醒")


async def case_rp_stat() -> None:
    p, ctx = make_plugin()
    ok, resp, intercept = await p.cmd_stat(text="/rp_stat", stream_id="s12")
    check(ok and intercept == 2, f"/rp_stat 返回三元组 (ok={ok}, intercept={intercept})")
    check(ctx.send.sent and "[复读机状态]" in ctx.send.sent[-1]["text"], "/rp_stat 输出状态摘要")
    check("最近复读: 无记录" in ctx.send.sent[-1]["text"], "无记录时输出占位信息")


async def main_async() -> None:
    await case_trigger_and_content()
    await case_not_enough()
    await case_memory_ttl_expiry()
    await case_cooldown_blocks_other_text()
    await case_filters()
    await case_exclude_media()
    await case_normalize()
    await case_planner_guard_once()
    await case_planner_guard_edge()
    await case_planner_guard_items()
    await case_self_and_name_filter()
    await case_sticker_repeat()
    await case_sticker_gates()
    await case_sticker_new_host_payload()
    await case_cunzhi()
    await case_face_repeat()
    await case_planner_guard_sticker()
    await case_face_adapter_probe()
    await case_disabled()
    await case_lifecycle()
    await case_config_field_consistency()
    await case_manifest_capabilities()
    await case_rp_stat()

    from Mai_repeater.plugin import RepeaterPlugin, create_plugin

    instance = create_plugin()
    check(isinstance(instance, RepeaterPlugin), "create_plugin() 工厂函数")
    check(RepeaterPlugin._preview("这是一条特别长的复读内容需要被截断展示出来哈哈", 10) == "这是一条特别长的复读…", "_preview 截断正确")

    print("\n全部用例通过 ✅")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    try:
        main()
    except AssertionError:
        traceback.print_exc()
        sys.exit(1)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
