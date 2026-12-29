"""麦麦的本质就是复读机（Mai_repeater）WebUI 配置模型。

配置项分组：
- plugin: 插件总开关
- repeat: 复读触发参数（阈值、窗口、冷却、延迟、归一化）
- once: 一次复读记忆（同一句话只复读一次）
- planner_guard: planner 防复读守卫（复读后向 planner 注入状态提示）
- filter: 发送人过滤（其他 bot、麦麦自己）
- sticker: 表情包复读（跟发同款图片/GIF 表情）
- qq_face: QQ 原生表情复读（跟发真实 QQ 小黄脸）
- debug: 调试选项（消息结构 dump、冗余日志）
"""

from __future__ import annotations

from typing import ClassVar, Literal

from maibot_sdk import Field, PluginConfigBase

CONFIG_SCHEMA_VERSION = "1.1.0"


class PluginConfig(PluginConfigBase):
    """插件总开关。"""

    __ui_label__: ClassVar[str] = "插件设置"
    __ui_order__: ClassVar[int] = 0

    config_version: str = Field(
        default=CONFIG_SCHEMA_VERSION,
        description="配置 schema 版本，请勿手动修改。",
        json_schema_extra={
            "disabled": True,
            "hidden": True,
            "label": "配置版本",
            "order": 99,
        },
    )
    enabled: bool = Field(
        default=True,
        description="是否启用复读插件。关闭后不检测也不复读。",
        json_schema_extra={
            "label": "启用插件",
            "hint": "总开关，关闭后消息监听与 planner 守卫全部停用。",
        },
    )


class RepeatConfig(PluginConfigBase):
    """复读触发参数。"""

    __ui_label__: ClassVar[str] = "复读触发"
    __ui_order__: ClassVar[int] = 1

    enabled: bool = Field(
        default=True,
        description="启用普通复读（关闭后麦麦完全不跟读，可只保留寸止）",
        json_schema_extra={
            "label": "启用普通复读",
            "hint": "普通复读总开关（文字/表情包/QQ表情跟读都受它控制）。关闭后再开启「复读寸止」，即为纯「只寸止不复读」模式。",
        },
    )
    min_count: int = Field(
        default=3,
        description="触发复读所需的相同消息条数（含触发那条）",
        json_schema_extra={
            "label": "复读条数阈值",
            "hint": "滑动窗口内同一文本达到该条数才判定为复读，默认 3。",
        },
    )
    min_senders: int = Field(
        default=3,
        description="触发复读所需的不同发送人数",
        json_schema_extra={
            "label": "不同发送人数",
            "hint": "相同消息必须来自至少 N 个不同的人才算群友复读，默认 3。",
        },
    )
    window_seconds: float = Field(
        default=120.0,
        description="滑动窗口时长（秒），窗口外的消息不参与判定",
        json_schema_extra={
            "label": "检测窗口（秒）",
            "hint": "复读判定的时间范围，默认 120 秒。",
        },
    )
    max_text_length: int = Field(
        default=300,
        description="超过该长度的消息不参与复读（防灌长文诱导）",
        json_schema_extra={
            "label": "最大复读长度",
            "hint": "0 表示不限制。发送本身不受影响（直发原样单条），仅限制复读触发。",
        },
    )
    cooldown_seconds: float = Field(
        default=90.0,
        description="同一群聊两次复读之间的最小间隔（秒）",
        json_schema_extra={
            "label": "复读冷却（秒）",
            "hint": "冷却期内即使有新的复读潮也不跟，防止连续刷屏。",
        },
    )
    delay_min: float = Field(
        default=0.5,
        description="复读前随机延迟下限（秒）",
        json_schema_extra={
            "label": "延迟下限（秒）",
            "hint": "让复读显得自然，设为 0 可立即发送。",
        },
    )
    delay_max: float = Field(
        default=2.0,
        description="复读前随机延迟上限（秒）",
        json_schema_extra={
            "label": "延迟上限（秒）",
            "hint": "实际延迟在上下限间随机取值。",
        },
    )
    case_insensitive: bool = Field(
        default=False,
        description="判定相同文本时是否忽略大小写",
        json_schema_extra={
            "label": "忽略大小写",
            "hint": "开启后 ABC 与 abc 视为同一句话。",
        },
    )
    normalize_whitespace: bool = Field(
        default=True,
        description="判定时合并连续空白并去首尾空白",
        json_schema_extra={
            "label": "空白归一化",
            "hint": "开启后「哈哈  哈哈」与「哈哈 哈哈」视为同一句话；复读时仍发送原文。",
        },
    )


class OnceConfig(PluginConfigBase):
    """一次复读记忆。"""

    __ui_label__: ClassVar[str] = "一次复读记忆"
    __ui_order__: ClassVar[int] = 4

    repeated_memory_ttl: float = Field(
        default=300.0,
        description="同一句话的已复读记忆时长（秒），0 表示本次运行内永久记忆",
        json_schema_extra={
            "label": "已复读记忆时长（秒）",
            "hint": "记忆期内同一句话绝不复读第二次（需求：上下文里同一句话只复读一次）。默认 5 分钟，只覆盖当次复读潮的上下文；设太长会导致群友过一阵再刷同一个梗时麦麦不跟，显得反应迟钝。",
        },
    )


class PlannerGuardConfig(PluginConfigBase):
    """planner 防复读守卫。"""

    __ui_label__: ClassVar[str] = "planner 守卫"
    __ui_order__: ClassVar[int] = 5

    enabled: bool = Field(
        default=True,
        description="复读后向 planner 注入一次状态提示，防止其自主决定再次复读",
        json_schema_extra={
            "label": "启用 planner 守卫",
            "hint": "通过 maisaka.planner.before_request 注入：MaiBot 1.2.5+ 走 Context Items（追加 SystemMessageItem），旧版走 extra_prompt。只注入一次——planner 默认动作是 no_reply，持续注入抑制性提示会压低发言命中。",
        },
    )
    pending_ttl: float = Field(
        default=180.0,
        description="待注入提示的有效期（秒）。超过该时间仍未被 planner 请求消费则作废",
        json_schema_extra={
            "label": "提示有效期（秒）",
            "hint": "复读后只等最近一次 planner 决策：期间命中就注入一次并立即消费；超时说明该复读潮已结束，提示作废不再注入。默认 3 分钟。",
        },
    )


class CunzhiConfig(PluginConfigBase):
    """复读寸止（打断过长复读）。"""

    __ui_label__: ClassVar[str] = "复读寸止"
    __ui_order__: ClassVar[int] = 3

    enabled: bool = Field(
        default=True,
        description="开启复读寸止：复读次数超过阈值时打断复读潮",
        json_schema_extra={
            "label": "启用复读寸止",
            "hint": "当同一内容在窗口内出现次数超过阈值时，麦麦不再跟着复读，改为发送设定的打断内容。"
            "与「普通复读」同时开启时，寸止优先（解决开了复读就没法寸止的冲突）。",
        },
    )
    threshold: int = Field(
        default=3,
        description="寸止阈值：同一内容出现次数【大于】该值时触发（默认 3，即第 4 条时触发）",
        json_schema_extra={
            "label": "寸止阈值（次）",
            "hint": "严格大于才触发：默认 3 表示第 1~3 条正常，第 4 条打断。设 0 则第 1 条就打断。",
        },
    )
    mode: Literal["text", "image"] = Field(
        default="text",
        description="寸止发送内容类型：text=设定的话，image=指定表情包",
        json_schema_extra={
            "label": "寸止方式",
            "hint": "只能选 text 或 image：text 发送下方「寸止台词」；image 发送「寸止图片路径」指定的图片（作为图片消息发出）。",
        },
    )
    text: str = Field(
        default="你想加一吗？",
        description="text 模式下发送的台词",
        json_schema_extra={
            "label": "寸止台词",
            "hint": "mode=text 时原样发送，默认「你想加一吗？」。",
        },
    )
    image: str = Field(
        default="",
        description="image 模式下使用的图片路径（支持插件数据目录相对路径或服务器绝对路径，留空用默认图）",
        json_schema_extra={
            "label": "寸止图片路径",
            "hint": "留空 = 默认图（首次运行自动把内置图复制到插件数据目录 cunzhi_default.jpg，可直接替换该文件换图）；"
            "填文件名/相对路径 = 相对插件数据目录；也可填服务器上的绝对路径。",
        },
    )
    window_seconds: float = Field(
        default=60.0,
        description="寸止计数窗口（秒），窗口外的旧消息不计入次数",
        json_schema_extra={
            "label": "统计窗口（秒）",
            "hint": "统计最近 N 秒内同一内容出现了几次，默认 60 秒。",
        },
    )
    cooldown_seconds: float = Field(
        default=60.0,
        description="两次寸止之间的最小间隔（秒）；冷却期内刷屏也不会复读",
        json_schema_extra={
            "label": "寸止冷却（秒）",
            "hint": "防止连续打断刷屏。冷却期内超过阈值的复读会被抑制（麦麦不跟着复读）。",
        },
    )


class FilterConfig(PluginConfigBase):
    """发送人过滤。"""

    __ui_label__: ClassVar[str] = "过滤设置"
    __ui_order__: ClassVar[int] = 6

    ignored_user_ids: list[str] = Field(
        default_factory=list,
        description="不参与复读判定的发送人 user_id 列表（如其他机器人）",
        json_schema_extra={
            "label": "忽略的发送人",
            "hint": "这些账号的消息既不计数也不触发复读，可填其他复读 bot 的 QQ 防止对撞。",
        },
    )
    bot_user_ids: list[str] = Field(
        default_factory=list,
        description="麦麦自己的 user_id 列表（手动补充，自动识别失败时用）",
        json_schema_extra={
            "label": "机器人自身 ID（手动）",
            "hint": "自动识别（默认开启）拿不到身份时，可在这里手动填麦麦的 QQ 号。",
        },
    )
    auto_exclude_self: bool = Field(
        default=True,
        description="自动从主程序配置读取机器人账号，不复读自己发的消息",
        json_schema_extra={
            "label": "不复读自己说的",
            "hint": "通过 ctx.config 读取 bot.qq_account / bot.platforms，并结合消息自带的账号标识判断。"
            "适配器把机器人自己的消息回送时，这些消息不会参与复读计数。",
        },
    )
    exclude_bot_names: bool = Field(
        default=True,
        description="复读文本中出现机器人昵称/别名时不复读",
        json_schema_extra={
            "label": "含自己名字不复读",
            "hint": "通过 ctx.config 读取 bot.nickname 与 bot.alias_names。例如文本里有「麦麦」就不跟读，"
            "避免复读出带自己名字的内容。",
        },
    )
    bot_names_extra: list[str] = Field(
        default_factory=list,
        description="额外需要识别的机器人称呼（补充主程序别名）",
        json_schema_extra={
            "label": "额外称呼",
            "hint": "主程序里没配的昵称可以在这里补充，命中即不复读。",
        },
    )
    exclude_non_text: bool = Field(
        default=True,
        description="图片/表情/语音/视频/文件等非文本消息不参与复读",
        json_schema_extra={
            "label": "排除非文本消息",
            "hint": "按消息组件类型判定。插件只能发文字，复读表情包会变成发一段占位文本，所以默认排除。",
        },
    )
    exclude_keywords: list[str] = Field(
        default_factory=lambda: ["表情包", "[表情]", "[图片]", "[动画表情]", "[语音]", "[视频]", "[文件]"],
        description="消息文本命中任一关键词时不参与复读",
        json_schema_extra={
            "label": "排除关键词",
            "hint": "MaiBot 会把表情包消息文本化成「[表情包：xxx]」这类占位，默认已排除（[表情] 是未知QQ表情的占位）。留空表示不按关键词排除。",
        },
    )


class StickerConfig(PluginConfigBase):
    """表情包复读。"""

    __ui_label__: ClassVar[str] = "表情包复读"
    __ui_order__: ClassVar[int] = 2

    enabled: bool = Field(
        default=True,
        description="群友复读同一张表情包（图片/GIF/商城大表情）时，跟发同款",
        json_schema_extra={
            "label": "启用表情包复读",
            "hint": "识别纯表情消息（单条只有一个表情组件），按图片内容指纹判定「同款」，"
            "通过 ctx.send.emoji 原样回发。图片数据在内存中有数量与字节双上限缓存，自动过期清理。",
        },
    )


class QQFaceConfig(PluginConfigBase):
    """QQ 原生表情复读。"""

    __ui_label__: ClassVar[str] = "QQ原生表情复读"
    __ui_order__: ClassVar[int] = 3

    enabled: bool = Field(
        default=True,
        description="群友复读同一个QQ原生表情（小黄脸）时，跟发同款",
        json_schema_extra={
            "label": "启用QQ原生表情复读",
            "hint": "QQ表情在入站时会被文本化成「[微笑]」，插件按内置映射表反查表情 id 后跟发。"
            "关闭后 QQ 表情按普通文本参与复读（发出的是 [微笑] 字面文本）。",
        },
    )
    send_native: bool = Field(
        default=True,
        description="发送真实QQ表情（face 消息段）。仅适配 snowluma-adapter",
        json_schema_extra={
            "label": "发送真实QQ表情（仅 snowluma-adapter）",
            "hint": "⚠️ 仅适配 snowluma-adapter：开启后通过 face 消息段发送真实QQ表情，发送失败直接放弃本次跟发（不会改发文字）；"
            "使用其他适配器请关闭本项，将以 [微笑] 文本形式复读。",
        },
    )


class DebugConfig(PluginConfigBase):
    """调试选项。"""

    __ui_label__: ClassVar[str] = "调试"
    __ui_order__: ClassVar[int] = 7

    dump_message_structure: bool = Field(
        default=False,
        description="首条入站消息时输出完整序列化结构，便于核对 stream_id/user_id 字段名",
        json_schema_extra={
            "label": "dump 消息结构",
            "hint": "首次部署建议开启，确认字段提取正确后关闭。仅输出一次。",
        },
    )
    verbose_log: bool = Field(
        default=False,
        description="输出窗口计数等冗余调试日志",
        json_schema_extra={
            "label": "冗余日志",
            "hint": "排查触发问题时开启。",
        },
    )


class RepeaterSettings(PluginConfigBase):
    """麦麦复读机完整配置。"""

    plugin: PluginConfig = Field(default_factory=PluginConfig)
    repeat: RepeatConfig = Field(default_factory=RepeatConfig)
    sticker: StickerConfig = Field(default_factory=StickerConfig)
    cunzhi: CunzhiConfig = Field(default_factory=CunzhiConfig)
    once: OnceConfig = Field(default_factory=OnceConfig)
    planner_guard: PlannerGuardConfig = Field(default_factory=PlannerGuardConfig)
    filter: FilterConfig = Field(default_factory=FilterConfig)
    sticker: StickerConfig = Field(default_factory=StickerConfig)
    qq_face: QQFaceConfig = Field(default_factory=QQFaceConfig)
    debug: DebugConfig = Field(default_factory=DebugConfig)
