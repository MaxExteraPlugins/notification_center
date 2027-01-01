from typing import Any, Dict, List
import json
import os
import time
import threading

from base_plugin import BasePlugin, HookResult, MenuItemData, MenuItemType, MethodHook
from ui.settings import Header, Switch, Divider, Text, Selector
from ui.alert import AlertDialogBuilder
from ui.bulletin import BulletinHelper
from android_utils import run_on_ui_thread, OnClickListener
from client_utils import get_last_fragment, run_on_queue, GLOBAL_QUEUE
from file_utils import get_plugins_dir, ensure_dir_exists
from java import jclass, jint, dynamic_proxy
from java.util import Locale
from hook_utils import find_class, get_private_field
import weakref

from android.graphics import Typeface
from android.os import Bundle
from android.text import TextUtils
from android.util import TypedValue
from android.view import Gravity, View
from android.widget import LinearLayout, ScrollView, TextView

from org.telegram.messenger import AndroidUtilities, MessagesController, UserConfig
from org.telegram.messenger import R as R_tg
from org.telegram.ui import ChatActivity
from org.telegram.ui.ActionBar import Theme
from org.telegram.ui.Components import AvatarDrawable, BackupImageView, LayoutHelper

__id__ = "notification_center"
__name__ = "Notification Center"
__description__ = "Discord-style notification center: saves replies to your messages and mentions of you."
__author__ = "@itNotMax - @MaxExteraPlugins"
__version__ = "5.1.10"

def _tl_new_compat(*names):
    for _n in names:
        try:
            _c = jclass(_n)
            if _c is not None:
                return _c()
        except Exception:
            pass
    return None

__icon__ = "MaxExteraPluginsStickers/10"
__min_version__ = "13.1.1"
__app_version__ = ">=12.5.1"
__sdk_version__ = ">=1.4.3.3"

DEX_ENTRY_CLASS = "com.exteraplugins.nc.Main"
DEX_BEGIN = "__DEX_BEGIN__"
DEX_END = "__DEX_END__"


def _read_dex_payload():
    import base64
    import zlib
    _dex_b64 = globals().get("_DEX_PAYLOAD")
    if _dex_b64:
        import base64, zlib
        return zlib.decompress(base64.b64decode(_dex_b64))
    with open(__file__, "r", encoding="utf-8") as f:
        text = f.read()
    body = text.split("# " + DEX_BEGIN, 1)[1].split("# " + DEX_END, 1)[0]
    payload = ""
    if "_DEX_PAYLOAD" in body:
        import ast
        for node in ast.parse(body.strip()).body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_DEX_PAYLOAD" for t in node.targets):
                payload = ast.literal_eval(node.value) or ""
    if not payload:
        raise RuntimeError("embedded dex payload is empty")
    return zlib.decompress(base64.b64decode(payload))


class DexBridge:
    def __init__(self):
        self.clazz = None
        self.methods = {}
        self.loaded = False

    def load(self):
        if self.loaded:
            return
        ctx = jclass("org.telegram.messenger.ApplicationLoader").applicationContext
        if not ctx:
            raise RuntimeError("application context is not available")
        byte_buffer = jclass("java.nio.ByteBuffer")
        loader = jclass("dalvik.system.InMemoryDexClassLoader")(
            byte_buffer.wrap(_read_dex_payload()),
            ctx.getClassLoader(),
        )
        self.clazz = loader.loadClass(DEX_ENTRY_CLASS)
        for m in self.clazz.getDeclaredMethods():
            m.setAccessible(True)
            self.methods[str(m.getName())] = m
        self.methods["load"].invoke(None)
        self.loaded = True

    def call(self, name, *args):
        try:
            if self.loaded and name in self.methods:
                return self.methods[name].invoke(None, *args)
        except Exception as e:
            pass
        return None

    def unload(self):
        try:
            if self.loaded and "unload" in self.methods:
                self.methods["unload"].invoke(None)
        except Exception:
            pass
        self.loaded = False

STRINGS = {
    "en": {
        "unknown": "Unknown",
        "unknown_chat": "Unknown chat",
        "just_now": "just now",
        "min_ago": "{} min. ago",
        "hours_ago": "{} h. ago",
        "days_ago": "{} d. ago",
        "user_prefix": "User",
        "chat_prefix": "Chat",
        "archive_empty": "Archive is empty\n\nNotifications older than 3 days will be moved here automatically",
        "no_notifications": "No notifications yet\n\nReplies to your messages and @mentions will appear here",
        "notification_1": "notification",
        "notification_few": "notifications",
        "notification_many": "notifications",
        "media_placeholder": "[media]",
        "notification_center": "Notification Center",
        "notifications_tab": "Notifications",
        "archive_tab": "Archive",
        "clear_all": "Clear all",
        "close": "Close",
        "clear_all_title": "Clear all",
        "clear_all_confirm": "Are you sure you want to delete all notifications?",
        "btn_delete": "Delete",
        "btn_cancel": "Cancel",
        "archive_cleared": "Archive cleared",
        "all_cleared": "All notifications cleared",
        "pill_unavailable": "Pill Stack unavailable: missing {}",
        "pill_already": "Already added to Pill Stack",
        "link_error": "Failed to open link",
        "header_localization": "Localization",
        "language": "Language",
        "header_info": "Information",
        "docs": "Documentation",
        "author_channel": "Author's channel",
        "header_nc": "Notification Center",
        "open_nc": "Open Notification Center",
        "header_button": "Button placement",
        "side_menu": "Side menu",
        "side_menu_sub": "Add button to side menu",
        "main_screen": "Main screen",
        "main_screen_sub": "Add icon to main screen",
        "header_archiving": "Archiving",
        "auto_archive": "Auto archiving",
        "auto_archive_sub": "Move notifications older than 3 days to archive. Removed from archive after 7 days",
        "archive_replied": "Archive after reply",
        "archive_replied_sub": "Automatically archive notifications you replied to or reacted to",
        "header_clearing": "Clearing notifications",
        "confirm_clear": "Clear confirmation",
        "confirm_clear_sub": "Ask for confirmation when clearing all notifications",
        "close_after_clear": "Close after clearing",
        "close_after_clear_sub": "Close notification center after clearing all",
        "header_pill": "Pill Stack",
        "show_pill": "Show in Pill Stack",
        "show_pill_sub": "Show notification count in search bar",
        "header_navbar": "Navigation bar",
        "nav_button": "Navigation bar button",
        "nav_button_sub": "Show a Notification Center button on the bottom navigation bar",
        "pill_1": "ping",
        "pill_many": "pings",
    },
    "ru": {
        "unknown": "Неизвестно",
        "unknown_chat": "Неизвестный чат",
        "just_now": "только что",
        "min_ago": "{} мин. назад",
        "hours_ago": "{} ч. назад",
        "days_ago": "{} дн. назад",
        "user_prefix": "Пользователь",
        "chat_prefix": "Чат",
        "archive_empty": "Архив пуст\n\nУведомления старше 3 дней будут перемещены сюда автоматически",
        "no_notifications": "Уведомлений пока нет\n\nОтветы на ваши сообщения и @упоминания появятся здесь",
        "notification_1": "уведомление",
        "notification_few": "уведомления",
        "notification_many": "уведомлений",
        "media_placeholder": "[медиа]",
        "notification_center": "Центр уведомлений",
        "notifications_tab": "Уведомления",
        "archive_tab": "Архив",
        "clear_all": "Очистить все",
        "close": "Закрыть",
        "clear_all_title": "Очистить все",
        "clear_all_confirm": "Вы уверены, что хотите удалить все уведомления?",
        "btn_delete": "Удалить",
        "btn_cancel": "Отмена",
        "archive_cleared": "Архив очищен",
        "all_cleared": "Все уведомления очищены",
        "pill_unavailable": "Pill Stack недоступен: отсутствует {}",
        "pill_already": "Уже добавлено в Pill Stack",
        "link_error": "Не удалось открыть ссылку",
        "header_localization": "Локализация",
        "language": "Язык",
        "header_info": "Информация",
        "docs": "Документация",
        "author_channel": "Канал автора",
        "header_nc": "Центр уведомлений",
        "open_nc": "Открыть центр уведомлений",
        "header_button": "Расположение кнопки",
        "side_menu": "Боковое меню",
        "side_menu_sub": "Добавить кнопку в боковое меню",
        "main_screen": "Главный экран",
        "main_screen_sub": "Добавить иконку на главный экран",
        "header_archiving": "Архивирование",
        "auto_archive": "Автоматическое архивирование",
        "auto_archive_sub": "Перемещать уведомления старше 3 дней в архив. Из архива удаляются через 7 дней",
        "archive_replied": "Архивировать после ответа",
        "archive_replied_sub": "Автоматически перемещать в архив уведомления, на которые вы ответили или поставили реакцию",
        "header_clearing": "Очистка уведомлений",
        "confirm_clear": "Подтверждение очистки",
        "confirm_clear_sub": "Запрашивать подтверждение при очистке всех уведомлений",
        "close_after_clear": "Закрыть после очистки",
        "close_after_clear_sub": "Закрыть центр уведомлений после очистки всех",
        "header_pill": "Pill Stack",
        "show_pill": "Показать в Pill Stack",
        "show_pill_sub": "Показывать количество уведомлений в строке поиска",
        "header_navbar": "Панель навигации",
        "nav_button": "Кнопка на панели навигации",
        "nav_button_sub": "Добавить кнопку центра уведомлений на нижнюю панель навигации",
        "pill_1": "пинг",
        "pill_many": "пингов",
    },
}

_lock = threading.Lock()
_notif_cache = {}
_expanded_dialogs = set()
_expanded_archive_dialogs = set()

def _get_expanded_set(is_archive):
    return _expanded_archive_dialogs if is_archive else _expanded_dialogs

MATCH_PARENT = -1
WRAP_CONTENT = -2

NC_PILL_ID = 23000001
NC_PILL_TAG = "nc_pill"
NC_BUTTON_ID = 230
NC_NAV_TAB_TAG = "nc_nav_tab"

THREE_DAYS = 3 * 86400
SEVEN_DAYS = 7 * 86400


def _safe_color(color_val):
    try:
        c = int(color_val)
        c = c & 0xFFFFFFFF
        if c == 0:
            return jint(0xFF000000)
        if (c & 0xFF000000) == 0 and c != 0:
            c = c | 0xFF000000
        if c > 0x7FFFFFFF:
            c = c - 0x100000000
        return jint(int(c))
    except:
        return jint(0xFF000000)


def _safe_alpha_color(color_val, alpha):
    try:
        c = int(color_val) & 0xFFFFFFFF
        c = (c & 0x00FFFFFF) | ((alpha & 0xFF) << 24)
        if c > 0x7FFFFFFF:
            c = c - 0x100000000
        return jint(int(c))
    except:
        return jint(0x1A000000)


# ============================================================
# Material Design 3 (M3 / Material You) Pure-Python UI Helpers
# (Zero calls to Java Color.red/green/blue/rgb for Chaquopy safety)
# ============================================================

def _m3_int(val):
    v = getattr(val, "value", val)
    return int(v)


def _m3_i32(val):
    v = _m3_int(val) & 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def _m3_with_alpha(color_int, alpha_byte):
    return _m3_i32(((_m3_int(alpha_byte) & 0xFF) << 24) | (_m3_int(color_int) & 0x00FFFFFF))


def _m3_blend(c1, c2, ratio):
    c1 = _m3_int(c1) & 0xFFFFFFFF
    c2 = _m3_int(c2) & 0xFFFFFFFF
    inv = 1.0 - float(ratio)
    r1, g1, b1 = (c1 >> 16) & 0xFF, (c1 >> 8) & 0xFF, c1 & 0xFF
    r2, g2, b2 = (c2 >> 16) & 0xFF, (c2 >> 8) & 0xFF, c2 & 0xFF
    r = max(0, min(255, int(r1 * inv + r2 * ratio)))
    g = max(0, min(255, int(g1 * inv + g2 * ratio)))
    b = max(0, min(255, int(b1 * inv + b2 * ratio)))
    return _m3_i32(0xFF000000 | (r << 16) | (g << 8) | b)


class _M3Palette:
    @staticmethod
    def _sys_color(ctx, name, fallback):
        try:
            Build = jclass("android.os.Build")
            if ctx is not None and int(Build.VERSION.SDK_INT) >= 31:
                res_id = int(ctx.getResources().getIdentifier(name, "color", "android"))
                if res_id != 0:
                    return _m3_i32(ctx.getColor(res_id))
        except Exception:
            pass
        return _m3_i32(fallback)

    @classmethod
    def resolve(cls, ctx=None):
        is_dark = False
        try:
            is_dark = bool(Theme.isCurrentThemeDark())
        except Exception:
            pass
        return cls(ctx, is_dark)

    def __init__(self, ctx, is_dark):
        self.dark = bool(is_dark)
        if self.dark:
            n900 = self._sys_color(ctx, "system_neutral1_900", 0xFF191C20)
            n800 = self._sys_color(ctx, "system_neutral1_800", 0xFF2E3135)
            n1000 = self._sys_color(ctx, "system_neutral1_1000", 0xFF0C0E12)
            n100 = self._sys_color(ctx, "system_neutral1_100", 0xFFE2E2E9)
            nv200 = self._sys_color(ctx, "system_neutral2_200", 0xFFC4C6D0)
            nv400 = self._sys_color(ctx, "system_neutral2_400", 0xFF8E9099)
            nv700 = self._sys_color(ctx, "system_neutral2_700", 0xFF44474F)

            self.surface = _m3_blend(n900, n1000, 0.55)
            self.surfaceContainerLow = _m3_blend(n900, n1000, 0.25)
            self.surfaceContainer = n900
            self.surfaceContainerHigh = _m3_blend(n900, n800, 0.45)
            self.surfaceContainerHighest = _m3_blend(n900, n800, 0.85)

            self.primary = self._sys_color(ctx, "system_accent1_200", 0xFFB0C6FF)
            self.onPrimary = self._sys_color(ctx, "system_accent1_800", 0xFF002D6E)
            self.primaryContainer = self._sys_color(ctx, "system_accent1_700", 0xFF28437F)
            self.onPrimaryContainer = self._sys_color(ctx, "system_accent1_100", 0xFFD9E2FF)

            self.secondaryContainer = self._sys_color(ctx, "system_accent2_700", 0xFF3E4759)
            self.onSecondaryContainer = self._sys_color(ctx, "system_accent2_100", 0xFFDAE2F9)

            self.onSurface = n100
            self.onSurfaceVariant = nv200
            self.outline = nv400
            self.outlineVariant = nv700

            self.errorFg = _m3_i32(0xFFFF8982)
            self.errorBg = _m3_i32(0x33EF4444)
            self.errorSolid = _m3_i32(0xFFFF6E68)
            self.onErrorSolid = _m3_i32(0xFF410002)
        else:
            n10 = self._sys_color(ctx, "system_neutral1_10", 0xFFFBFBFF)
            n50 = self._sys_color(ctx, "system_neutral1_50", 0xFFF0F1F8)
            n100 = self._sys_color(ctx, "system_neutral1_100", 0xFFE3E5EE)
            n900 = self._sys_color(ctx, "system_neutral1_900", 0xFF1A1B20)
            nv700 = self._sys_color(ctx, "system_neutral2_700", 0xFF45464F)
            nv500 = self._sys_color(ctx, "system_neutral2_500", 0xFF757780)
            nv200 = self._sys_color(ctx, "system_neutral2_200", 0xFFC5C6D0)

            self.surface = _m3_blend(n10, n50, 0.25)
            self.surfaceContainerLow = _m3_blend(n10, n50, 0.55)
            self.surfaceContainer = n50
            self.surfaceContainerHigh = _m3_blend(n50, n100, 0.50)
            self.surfaceContainerHighest = n100

            self.primary = self._sys_color(ctx, "system_accent1_600", 0xFF3E5AA9)
            self.onPrimary = _m3_i32(0xFFFFFFFF)
            self.primaryContainer = self._sys_color(ctx, "system_accent1_100", 0xFFD9E2FF)
            self.onPrimaryContainer = self._sys_color(ctx, "system_accent1_900", 0xFF001945)

            self.secondaryContainer = self._sys_color(ctx, "system_accent2_100", 0xFFDAE2F9)
            self.onSecondaryContainer = self._sys_color(ctx, "system_accent2_900", 0xFF131C2B)

            self.onSurface = n900
            self.onSurfaceVariant = nv700
            self.outline = nv500
            self.outlineVariant = nv200

            self.errorFg = _m3_i32(0xFFB3261E)
            self.errorBg = _m3_i32(0x22DC2626)
            self.errorSolid = _m3_i32(0xFFB3261E)
            self.onErrorSolid = _m3_i32(0xFFFFFFFF)

        self.rippleOnSurface = _m3_with_alpha(self.onSurface, 0x1A)
        self.rippleOnPrimary = _m3_with_alpha(self.onPrimary, 0x26)
        self.rippleOnContainer = _m3_with_alpha(self.onPrimaryContainer, 0x1F)
        self.rippleOnError = _m3_with_alpha(self.errorFg, 0x26)


def _m3_shape(bg_color, top_dp, bot_dp=None, stroke_color=0):
    if bot_dp is None:
        bot_dp = top_dp
    GradientDrawable = jclass("android.graphics.drawable.GradientDrawable")
    t_r = float(AndroidUtilities.dp(float(top_dp)))
    b_r = float(AndroidUtilities.dp(float(bot_dp)))
    gd = GradientDrawable()
    gd.setColor(_m3_i32(bg_color))
    gd.setCornerRadii([t_r, t_r, t_r, t_r, b_r, b_r, b_r, b_r])
    if stroke_color:
        gd.setStroke(AndroidUtilities.dp(1), _m3_i32(stroke_color))
    return gd


def _m3_ripple(bg_color, ripple_color, top_dp, bot_dp=None, stroke_color=0):
    if bot_dp is None:
        bot_dp = top_dp
    try:
        RippleDrawable = jclass("android.graphics.drawable.RippleDrawable")
        ColorStateList = jclass("android.content.res.ColorStateList")
        content = _m3_shape(bg_color, top_dp, bot_dp, stroke_color)
        mask = _m3_shape(0xFFFFFFFF, top_dp, bot_dp, 0)
        return RippleDrawable(ColorStateList.valueOf(_m3_i32(ripple_color)), content, mask)
    except Exception:
        return _m3_shape(bg_color, top_dp, bot_dp, stroke_color)


def _m3_haptic(view):
    try:
        if view is not None:
            HFC = jclass("android.view.HapticFeedbackConstants")
            view.performHapticFeedback(HFC.KEYBOARD_TAP)
    except Exception:
        pass


def _m3_nav_bottom():
    try:
        return int(AndroidUtilities.navigationBarHeight)
    except Exception:
        return 0


def _m3_capsule_button(context, text, bg_color, fg_color, ripple_color, on_click, stroke_color=0, pad_h=18, pad_v=10, text_size=14):
    btn = TextView(context)
    btn.setText(text)
    btn.setAllCaps(False)
    btn.setTextSize(TypedValue.COMPLEX_UNIT_DIP, float(text_size))
    btn.setTypeface(Typeface.DEFAULT_BOLD)
    btn.setTextColor(_m3_i32(fg_color))
    btn.setGravity(Gravity.CENTER)
    btn.setSingleLine(True)
    btn.setPadding(
        AndroidUtilities.dp(pad_h),
        AndroidUtilities.dp(pad_v),
        AndroidUtilities.dp(pad_h),
        AndroidUtilities.dp(pad_v),
    )
    btn.setBackground(_m3_ripple(bg_color, ripple_color, 999, 999, stroke_color))
    btn.setClickable(True)
    btn.setFocusable(True)

    def _wrapped(v):
        _m3_haptic(v)
        if on_click is not None:
            on_click(v)

    btn.setOnClickListener(OnClickListener(_wrapped))
    return btn


def _m3_make_dialog_transparent(builder_or_dialog):
    try:
        dlg = builder_or_dialog.get_dialog() if hasattr(builder_or_dialog, "get_dialog") else getattr(builder_or_dialog, "_dialog", builder_or_dialog)
        if dlg is not None:
            win = dlg.getWindow()
            if win is not None:
                ColorDrawable = jclass("android.graphics.drawable.ColorDrawable")
                win.setBackgroundDrawable(ColorDrawable(_m3_i32(0)))
    except Exception:
        pass


def _has_sliding_fragment(fragment):
    try:
        container = fragment.rightSlidingDialogContainer
        if container is not None:
            try:
                if container.hasFragment():
                    return True
            except:
                cf = get_private_field(container, "currentFragment")
                if cf is not None:
                    return True
    except:
        pass
    return False


def _data_dir():
    d = os.path.join(get_plugins_dir(), "notification_center_data")
    ensure_dir_exists(d)
    return d


def _data_path(account):
    return os.path.join(_data_dir(), f"notifications_{account}.json")


def _archive_path(account):
    return os.path.join(_data_dir(), f"archive_{account}.json")


def _replied_path(account):
    return os.path.join(_data_dir(), f"replied_{account}.json")


def _load_json(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except:
        return []


def _save_json(path, items):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)
    except:
        pass


def _load_notifications(account):
    if account in _notif_cache:
        return list(_notif_cache[account])
    data = _load_json(_data_path(account))
    _notif_cache[account] = list(data)
    return list(data)


def _save_notifications(account, items):
    _notif_cache[account] = list(items)
    _save_json(_data_path(account), items)


def _replied_key(dialog_id, msg_id):
    if dialog_id:
        return f"{int(dialog_id)}:{int(msg_id)}"
    return int(msg_id)


def _is_replied(replied_set, dialog_id, msg_id):
    return _replied_key(dialog_id, msg_id) in replied_set or int(msg_id) in replied_set


def _load_archive(account):
    return _load_json(_archive_path(account))


def _save_archive(account, items):
    _save_json(_archive_path(account), items)


def _load_replied(account):
    return set(_load_json(_replied_path(account)))


def _save_replied(account, items):
    _save_json(_replied_path(account), list(items))


def _get_user_name(user, default="Unknown"):
    if user is None:
        return default
    first = getattr(user, "first_name", "") or ""
    last = getattr(user, "last_name", "") or ""
    name = f"{first} {last}".strip()
    return name if name else default


def _get_chat_title(chat, default="Unknown chat"):
    if chat is None:
        return default
    return getattr(chat, "title", "") or default


def _navigate_to_message(dialog_id, msg_id):
    fragment = get_last_fragment()
    if not fragment:
        return
    args = Bundle()
    if dialog_id > 0:
        args.putLong("user_id", int(dialog_id))
    else:
        args.putLong("chat_id", int(-dialog_id))
    args.putInt("message_id", int(msg_id))
    chat_activity = ChatActivity(args)
    fragment.presentFragment(chat_activity)


def _run_archiving(account, auto_archive_enabled, auto_archive_replied_enabled):
    now = time.time()
    with _lock:
        notifs = _load_notifications(account)
        if not notifs:
            return

        if auto_archive_replied_enabled:
            replied_set = _load_replied(account)
            archive = _load_archive(account)
            keep = []
            for n in notifs:
                msg_id = n.get("msg_id", 0)
                dialog_id = n.get("dialog_id", 0)
                if _is_replied(replied_set, dialog_id, msg_id):
                    archive.insert(0, n)
                else:
                    keep.append(n)
            if len(keep) != len(notifs):
                _save_notifications(account, keep)
                notifs = keep
                archive = [a for a in archive if now - a.get("timestamp", 0) <= SEVEN_DAYS]
                if len(archive) > 500:
                    archive = archive[:500]
                _save_archive(account, archive)

        if auto_archive_enabled:
            archive = _load_archive(account)
            keep = []
            for n in notifs:
                if now - n.get("timestamp", 0) > THREE_DAYS:
                    archive.insert(0, n)
                else:
                    keep.append(n)
            if len(keep) != len(notifs):
                _save_notifications(account, keep)
                archive = [a for a in archive if now - a.get("timestamp", 0) <= SEVEN_DAYS]
                if len(archive) > 500:
                    archive = archive[:500]
                _save_archive(account, archive)
        else:
            archive = _load_archive(account)

        if archive:
            cleaned = [a for a in archive if now - a.get("timestamp", 0) <= SEVEN_DAYS]
            if len(cleaned) != len(archive):
                _save_archive(account, cleaned)


class ProcessNewMessagesHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def after_hooked_method(self, param):
        try:
            messages = param.args[0]
            if messages is None:
                return
            account = param.thisObject.currentAccount
            for i in range(messages.size()):
                msg_obj = messages.get(i)
                if msg_obj is None:
                    continue
                msg = msg_obj.messageOwner
                if msg is None:
                    continue
                self.plugin._process_message(msg, account)
        except:
            pass


class ChatActivitySendHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def before_hooked_method(self, param):
        try:
            self.plugin._track_reply_from_chat_activity(param.thisObject)
        except:
            pass


class HideFieldPanelHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def before_hooked_method(self, param):
        try:
            self.plugin._track_reply_from_chat_activity(param.thisObject)
        except:
            pass


class ReactionSendHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def before_hooked_method(self, param):
        try:
            if not self.plugin.get_setting("auto_archive_replied", False):
                return
            args = param.args
            if args is None:
                return
            msg_id = None
            dialog_id = 0
            try:
                arg_count = len(args)
            except:
                try:
                    arg_count = args.length
                except:
                    arg_count = 0
            for i in range(min(arg_count, 4)):
                try:
                    arg = args[i]
                    if arg is None:
                        continue
                    try:
                        mid = arg.getId()
                        if mid and int(mid) != 0:
                            msg_id = int(mid)
                            try:
                                did = arg.getDialogId()
                                if did:
                                    dialog_id = int(did)
                            except:
                                pass
                            break
                    except:
                        pass
                    try:
                        mid = get_private_field(arg, "id")
                        if mid and int(mid) != 0:
                            msg_id = int(mid)
                            break
                    except:
                        pass
                    try:
                        owner = get_private_field(arg, "messageOwner")
                        if owner is not None:
                            mid = getattr(owner, "id", 0)
                            if mid and int(mid) != 0:
                                msg_id = int(mid)
                                dialog_id = self.plugin._get_dialog_id(owner)
                                break
                    except:
                        pass
                except:
                    continue
            if msg_id is None or msg_id == 0:
                return
            account = UserConfig.selectedAccount
            with _lock:
                replied_set = _load_replied(account)
                replied_set.add(_replied_key(dialog_id, msg_id))
                if len(replied_set) > 1000:
                    replied_list = list(replied_set)
                    replied_set = set(replied_list[-1000:])
                _save_replied(account, replied_set)
            try:
                auto_archive = self.plugin.get_setting("auto_archive", True)
                auto_archive_replied = self.plugin.get_setting("auto_archive_replied", False)
                if auto_archive_replied:
                    _run_archiving(account, auto_archive, auto_archive_replied)
                    run_on_ui_thread(self.plugin._sync_to_dex, 0)
                    run_on_ui_thread(self.plugin._update_nav_badge, 0)
                    self.plugin._update_all_pills()
            except:
                pass
        except:
            pass


class NotificationCenterActionBarHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def after_hooked_method(self, param):
        try:
            fragment = param.thisObject
            if not self.plugin._is_main_dialogs_screen(fragment):
                return
            if _has_sliding_fragment(fragment):
                return
            self.plugin._add_icon_to_fragment(fragment)
        except:
            pass


class DialogsCreateViewHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def after_hooked_method(self, param):
        try:
            fragment = param.thisObject
            if not self.plugin._is_main_dialogs_screen(fragment):
                return
            self.plugin._sliding_open = False
            self.plugin._injected_btn = None
            run_on_ui_thread(lambda: self.plugin._add_icon_to_fragment(fragment), 300)
        except:
            pass


class DialogsFullyVisibleHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def after_hooked_method(self, param):
        try:
            fragment = param.thisObject
            if not self.plugin._is_main_dialogs_screen(fragment):
                return
            if _has_sliding_fragment(fragment):
                return
            run_on_ui_thread(lambda: self.plugin._add_icon_to_fragment(fragment), 200)
        except:
            pass


class SlidingPresentHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def after_hooked_method(self, param):
        try:
            self.plugin._on_sliding_opened()
        except:
            pass


class SlidingFinishPreviewHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def after_hooked_method(self, param):
        try:
            self.plugin._on_sliding_closed()
        except:
            pass


class NavTabHook:
    def __init__(self, plugin):
        self.plugin = plugin

    def after_hooked_method(self, param):
        try:
            if not self.plugin.get_setting("show_in_navbar", True):
                return
            activity = param.thisObject
            run_on_ui_thread(lambda: self.plugin._inject_nav_tab(activity), 150)
        except:
            pass



# ============================================================
# MaxExteraPlugins Shared Author & Channel Subscription Module
# ============================================================
class AuthorChannelHelper:
    GLOBAL_PREFS_NAME = "max_extera_plugins_global"
    HINT_TAG = "mep_sub_hint_cell"

    DEFAULT_LINKS = {
        "channel_username": "MaxExteraPlugins",
        "channel_url": "https://t.me/MaxExteraPlugins",
        "header": {"ru": "MaxExteraPlugins", "en": "MaxExteraPlugins"},
        "buttons": [
            {"title": {"ru": "Канал автора", "en": "Author's Channel"}, "icon": "msg_channel", "url": "https://t.me/MaxExteraPlugins"},
            {"title": {"ru": "Сообщить о баге", "en": "Report a bug"}, "icon": "msg_help", "url": "https://t.me/MaxExteraBot"},
            {"title": {"ru": "Исходный код", "en": "Source code"}, "icon": "msg_link", "url": "https://github.com/MaxExteraPlugins/notification_center"}
        ]
    }

    _TEXTS = {
        "hint_title": {"ru": "MaxExteraPlugins", "en": "MaxExteraPlugins"},
        "hint_subtitle": {
            "ru": "Вы используете наши плагины — будем рады подписке!",
            "en": "You use our plugins — we'd appreciate your subscription!"
        },
        "settings_channel": {"ru": "Канал автора", "en": "Author's Channel"},
        "settings_bug_report": {"ru": "Сообщить о баге", "en": "Report a bug"}
    }

    @classmethod
    def is_ru(cls) -> bool:
        try:
            from org.telegram.messenger import LocaleController
            lang = str(LocaleController.getInstance().getCurrentLocale().getLanguage() or "").lower()
            return lang in ("ru", "be", "uk", "kk")
        except Exception:
            return False

    @classmethod
    def tr(cls, key: str) -> str:
        entry = cls._TEXTS.get(key, {})
        return entry.get("ru" if cls.is_ru() else "en", entry.get("en", key))

    def __init__(self, plugin, icon_sticker=None):
        self.plugin = plugin
        self.icon_sticker = icon_sticker or getattr(plugin, "__icon__", "MaxExteraPluginsStickers/1")
        self._stopped = False
        self._not_sub_verified = False
        self._recheck_on_resume = False
        self._dialogs_hooks = []

    def _get_global_prefs(self):
        try:
            from org.telegram.messenger import ApplicationLoader
            ctx = ApplicationLoader.applicationContext
            if ctx is not None:
                return ctx.getSharedPreferences(self.GLOBAL_PREFS_NAME, 0)
        except Exception:
            pass
        return None

    def _get_g_bool(self, key: str, default: bool = False) -> bool:
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return bool(prefs.getBoolean(key, default))
        except Exception:
            pass
        return default

    def _set_g_bool(self, key: str, val: bool):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putBoolean(key, bool(val)).apply()
        except Exception:
            pass

    def _get_g_long(self, key: str, default: int = 0) -> int:
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return int(prefs.getLong(key, int(default)))
        except Exception:
            pass
        return int(default)

    def _set_g_long(self, key: str, val: int):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putLong(key, int(val)).apply()
        except Exception:
            pass

    def _get_g_str(self, key: str, default=None):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                return prefs.getString(key, default)
        except Exception:
            pass
        return default

    def _set_g_str(self, key: str, val: str):
        try:
            prefs = self._get_global_prefs()
            if prefs is not None:
                prefs.edit().putString(key, str(val)).apply()
        except Exception:
            pass

    def _is_globally_dismissed(self) -> bool:
        if self._get_g_bool("sub_card_dismissed", False):
            return True
        try:
            if bool(self.plugin.get_setting("never_show_sub_prompt", False)):
                self._set_g_bool("sub_card_dismissed", True)
                return True
        except Exception:
            pass
        return False

    def _is_globally_subscribed(self) -> bool:
        if self._get_g_bool("sub_was_subscribed", False):
            return True
        try:
            if bool(self.plugin.get_setting("was_subscribed", False)):
                self._set_g_bool("sub_was_subscribed", True)
                return True
        except Exception:
            pass
        return False

    def on_load(self):
        self._stopped = False
        self._not_sub_verified = False
        self._recheck_on_resume = False
        if not self._is_globally_dismissed() and not self._is_globally_subscribed():
            self._ensure_channel_resolved_async()
            self._install_dialogs_hooks()
            self._check_initial_subscription_flow()

    def on_event(self, event_type):
        try:
            if self._stopped or not self._recheck_on_resume:
                return
            if self._is_globally_dismissed() or self._is_globally_subscribed():
                self._recheck_on_resume = False
                self._hide_hint_now()
                return
            name = str(event_type).upper()
            if name.endswith("START") or name.endswith("RESUME"):
                self._recheck_on_resume = False
                def _bg_check():
                    try:
                        if self._stopped:
                            return
                        if self.is_subscribed():
                            self._set_g_bool("sub_was_subscribed", True)
                            try:
                                self.plugin.set_setting("was_subscribed", True)
                            except Exception:
                                pass
                            self._not_sub_verified = False
                            self._hide_hint_now()
                    except Exception:
                        pass
                from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
                run_on_queue(_bg_check, EXTERNAL_NETWORK_QUEUE)
        except Exception:
            pass

    def on_unload(self):
        self._stopped = True
        self._unhook_dialogs()

    def is_allowed(self) -> bool:
        return True

    def _get_links(self) -> dict:
        return self.DEFAULT_LINKS

    def _ensure_channel_resolved_async(self):
        def worker():
            try:
                if self._stopped:
                    return
                cid = self._get_g_long("resolved_channel_id", 0) or int(self.plugin.get_setting("resolved_channel_id", 0) or 0)
                if not cid:
                    links = self._get_links()
                    self._resolve_channel_in_telegram(links.get("channel_username", "MaxExteraPlugins"))
            except Exception:
                pass
        from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
        run_on_queue(worker, EXTERNAL_NETWORK_QUEUE)

    def _open_url(self, url: str, view=None):
        try:
            from org.telegram.messenger.browser import Browser
            from org.telegram.messenger import ApplicationLoader
            from client_utils import get_last_fragment
            ctx = None
            if view is not None:
                ctx = view.getContext()
            if ctx is None:
                frag = get_last_fragment()
                if frag is not None:
                    ctx = frag.getParentActivity()
            if ctx is None:
                ctx = ApplicationLoader.applicationContext
            Browser.openUrl(ctx, url)
        except Exception:
            pass

    def _resolve_channel_in_telegram(self, username: str):
        try:
            from org.telegram.messenger import UserConfig, MessagesController
            from org.telegram.tgnet import TLRPC, ConnectionsManager
            from client_utils import RequestCallback
            clean_user = str(username or "").lstrip("@")
            if not clean_user:
                return
            acc = int(UserConfig.selectedAccount)
            mc = MessagesController.getInstance(acc)
            if not mc:
                return
            req = _tl_new_compat("org.telegram.tlgen.TLMethod_contacts_resolveUsername", "org.telegram.tgnet.TLRPC$TL_contacts_resolveUsername")
            req.username = clean_user
            helper_ref = self
            def _on_resolved(response, error):
                try:
                    if helper_ref._stopped or error is not None or response is None:
                        return
                    chats = getattr(response, "chats", None)
                    if chats is not None and chats.size() > 0:
                        try:
                            MessagesController.getInstance(acc).putChats(chats, False)
                        except Exception:
                            pass
                        c = chats.get(0)
                        cid = int(getattr(c, "id", 0) or 0)
                        if cid > 0:
                            helper_ref._set_g_long("resolved_channel_id", cid)
                            try:
                                helper_ref.plugin.set_setting("resolved_channel_id", cid)
                            except Exception:
                                pass
                except Exception:
                    pass
            ConnectionsManager.getInstance(acc).sendRequest(req, RequestCallback(_on_resolved, acc))
        except Exception:
            pass

    def is_subscribed(self) -> bool:
        try:
            from org.telegram.messenger import UserConfig, MessagesController, MessagesStorage
            from java.lang import Long as JLong
            links = self._get_links()
            target = str(links.get("channel_username", "MaxExteraPlugins") or "MaxExteraPlugins").lower().lstrip("@")
            saved_cid = self._get_g_long("resolved_channel_id", 0) or int(self.plugin.get_setting("resolved_channel_id", 0) or 0)

            for acc in range(UserConfig.MAX_ACCOUNT_COUNT):
                try:
                    uconf = UserConfig.getInstance(acc)
                    if not uconf.isClientActivated():
                        continue

                    mc = MessagesController.getInstance(acc)
                    storage = MessagesStorage.getInstance(acc)

                    # 1. In-memory check by resolved_channel_id
                    if saved_cid and mc is not None:
                        try:
                            c = mc.getChat(JLong(saved_cid))
                            if c is not None:
                                left = bool(getattr(c, "left", True))
                                kicked = bool(getattr(c, "kicked", False))
                                if not left and not kicked:
                                    return True
                        except Exception:
                            pass

                    # 2. In-memory check by username
                    if mc is not None:
                        try:
                            chat = mc.getUserOrChat(target)
                            if chat is not None:
                                cid = int(getattr(chat, "id", 0) or 0)
                                if cid and not saved_cid:
                                    saved_cid = cid
                                    self._set_g_long("resolved_channel_id", cid)
                                    try:
                                        self.plugin.set_setting("resolved_channel_id", cid)
                                    except Exception:
                                        pass
                                left = bool(getattr(chat, "left", True))
                                kicked = bool(getattr(chat, "kicked", False))
                                if not left and not kicked:
                                    return True
                        except Exception:
                            pass

                    # 3. In-memory dialogs check
                    if mc is not None:
                        try:
                            dialog_lists = []
                            d_chan = getattr(mc, "dialogsChannelsOnly", None)
                            if d_chan is not None and d_chan.size() > 0:
                                dialog_lists.append(d_chan)
                            d_all = mc.getAllDialogs() if hasattr(mc, "getAllDialogs") else getattr(mc, "allDialogs", None)
                            if d_all is not None and d_all.size() > 0:
                                dialog_lists.append(d_all)

                            for d_list in dialog_lists:
                                limit = min(d_list.size(), 300)
                                for i in range(limit):
                                    d = d_list.get(i)
                                    did = getattr(d, "id", 0)
                                    if did < 0:
                                        cid = -did
                                        if saved_cid and cid == saved_cid:
                                            c = mc.getChat(JLong(cid))
                                            if c is not None:
                                                left = bool(getattr(c, "left", True))
                                                kicked = bool(getattr(c, "kicked", False))
                                                if not left and not kicked:
                                                    return True
                                        else:
                                            c = mc.getChat(JLong(cid))
                                            if c is not None:
                                                uname = str(getattr(c, "username", "") or "").lower()
                                                if uname == target:
                                                    if not saved_cid:
                                                        saved_cid = cid
                                                        self._set_g_long("resolved_channel_id", cid)
                                                        try:
                                                            self.plugin.set_setting("resolved_channel_id", cid)
                                                        except Exception:
                                                            pass
                                                    left = bool(getattr(c, "left", True))
                                                    kicked = bool(getattr(c, "kicked", False))
                                                    if not left and not kicked:
                                                        return True
                        except Exception:
                            pass

                    # 4. Storage check (SQLite on disk)
                    if storage is not None and saved_cid:
                        try:
                            if storage.containsLocalDialog(JLong(-saved_cid)):
                                c_sync = storage.getChatSync(JLong(saved_cid))
                                if c_sync is not None:
                                    left = bool(getattr(c_sync, "left", True))
                                    kicked = bool(getattr(c_sync, "kicked", False))
                                    if not left and not kicked:
                                        return True
                                else:
                                    return True
                        except Exception:
                            pass

                        try:
                            db = storage.getDatabase()
                            if db is not None:
                                cur = db.queryFinalized("SELECT did FROM dialogs WHERE did = ?", [JLong(-saved_cid)])
                                if cur is not None:
                                    has_row = bool(cur.next())
                                    cur.dispose()
                                    if has_row:
                                        return True
                        except Exception:
                            pass
                except Exception:
                    pass
        except Exception:
            pass
        return False

    def _build_author_items(self):
        from ui.settings import Header, Text
        links = self._get_links()
        buttons_config = links.get("buttons")

        author_items = []
        if isinstance(buttons_config, list):
            for btn in buttons_config:
                if not isinstance(btn, dict):
                    continue
                raw_url = btn.get("url")
                if isinstance(raw_url, dict):
                    keys = [
                        getattr(self.plugin, "id", None),
                        globals().get("__id__", None),
                        globals().get("__name__", None),
                        self.plugin.__class__.__name__
                    ]
                    keys += [k.lower() for k in keys if isinstance(k, str)]
                    resolved_url = ""
                    for k in keys:
                        if k and k in raw_url:
                            resolved_url = str(raw_url[k] or "").strip()
                            if resolved_url:
                                break
                    url = resolved_url
                elif isinstance(raw_url, str):
                    url = raw_url.strip()
                else:
                    url = ""

                if not url:
                    continue

                title_data = btn.get("title")
                if isinstance(title_data, dict):
                    title = title_data.get("ru" if self.is_ru() else "en") or title_data.get("en") or title_data.get("ru") or ""
                elif isinstance(title_data, str) and title_data:
                    title = title_data
                else:
                    title = btn.get("title_ru" if self.is_ru() else "title_en") or btn.get("title_ru") or btn.get("title_en") or ""

                if not title:
                    continue
                icon = str(btn.get("icon") or "msg_channel").strip()

                def make_click(u):
                    return lambda v=None: self._open_url(u, v)

                author_items.append(Text(text=title, icon=icon, on_click=make_click(url)))
        else:
            for k, text_key, icon_name in [
                ("channel_url", "settings_channel", "msg_channel"),
                ("bug_report_url", "settings_bug_report", "msg_help")
            ]:
                u = str(links.get(k) or "").strip()
                if u:
                    author_items.append(Text(text=self.tr(text_key), icon=icon_name, on_click=lambda v=None, target_u=u: self._open_url(target_u, v)))

        hdr = links.get("header") or "MaxExteraPlugins"
        if isinstance(hdr, dict):
            hdr_text = hdr.get("ru" if self.is_ru() else "en") or hdr.get("ru") or hdr.get("en") or "MaxExteraPlugins"
        else:
            hdr_text = str(hdr)
        return hdr_text, author_items

    def append_settings(self, original_items=None) -> list:
        from ui.settings import Header, Divider

        if original_items and any(getattr(x, "text", "") == "MaxExteraPlugins" for x in original_items if type(x).__name__ == "Header"):
            return original_items

        hdr_text, author_items = self._build_author_items()
        res = list(original_items) if original_items else []
        if author_items:
            if res and type(res[-1]).__name__ != "Divider":
                res.append(Divider())
            res.append(Header(text=hdr_text))
            res.extend(author_items)
        return res

    def prepend_settings(self, original_items=None) -> list:
        return self.append_settings(original_items)

    def _is_main_dialogs_screen(self, fragment) -> bool:
        try:
            if fragment is None:
                return False
            if str(fragment.getClass().getName()) != "org.telegram.ui.DialogsActivity":
                return False
            from hook_utils import get_private_field
            try:
                fid = get_private_field(fragment, "folderId")
                if fid is not None and int(fid) != 0:
                    return False
            except Exception:
                pass
            try:
                only_sel = get_private_field(fragment, "onlySelect")
                if bool(only_sel):
                    return False
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _get_current_dialogs_fragment(self):
        try:
            from java import jclass
            LaunchActivity = jclass("org.telegram.ui.LaunchActivity")
            if hasattr(LaunchActivity, "getLastFragmentIncludeMainTabs"):
                f = LaunchActivity.getLastFragmentIncludeMainTabs()
                if f is not None and self._is_main_dialogs_screen(f):
                    return f
        except Exception:
            pass
        try:
            from client_utils import get_last_fragment
            f = get_last_fragment()
            if f is not None and self._is_main_dialogs_screen(f):
                return f
        except Exception:
            pass
        return None

    def _install_dialogs_hooks(self):
        if self._dialogs_hooks:
            return
        try:
            from hook_utils import find_class
            from base_plugin import MethodHook
            hook_all = getattr(self.plugin, "hook_all_methods", None)
            if hook_all is None:
                return
            dialogs_clazz = find_class("org.telegram.ui.DialogsActivity")
            if dialogs_clazz is None:
                return
            helper_ref = self

            class _MepDialogsHook(MethodHook):
                def after_hooked_method(self, param):
                    try:
                        if helper_ref._stopped or not helper_ref._not_sub_verified:
                            return
                        if helper_ref._is_globally_dismissed() or helper_ref._is_globally_subscribed():
                            helper_ref._hide_hint_on_fragment(param.thisObject)
                            return
                        helper_ref._show_hint_on_fragment(param.thisObject)
                    except Exception:
                        pass

            h_cls = _MepDialogsHook()
            for mname in ("onResume", "onBecomeFullyVisible"):
                try:
                    uh = hook_all(dialogs_clazz, mname, h_cls)
                    if uh is not None:
                        if isinstance(uh, (list, tuple, set)):
                            self._dialogs_hooks.extend([h for h in uh if h is not None])
                        else:
                            self._dialogs_hooks.append(uh)
                except Exception:
                    pass
        except Exception:
            pass

    def _unhook_dialogs(self):
        unhook = getattr(self.plugin, "unhook_method", None)
        if unhook is not None:
            for h in self._dialogs_hooks:
                try:
                    unhook(h)
                except Exception:
                    pass
        self._dialogs_hooks = []

    def _dismiss_hint_forever(self, top_panel, cell):
        self._set_g_bool("sub_card_dismissed", True)
        self._not_sub_verified = False
        self._recheck_on_resume = False
        self._unhook_dialogs()
        try:
            from android.view import View
            if top_panel is not None and cell is not None:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, False)
                else:
                    cell.setVisibility(View.GONE)
        except Exception:
            pass

    def _hide_hint_on_fragment(self, fragment):
        try:
            if fragment is None:
                return
            from hook_utils import get_private_field
            from android.view import View
            top_panel = get_private_field(fragment, "topPanelLayout")
            if top_panel is None:
                return
            cell = top_panel.findViewWithTag(self.HINT_TAG)
            if cell is not None:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, False)
                else:
                    cell.setVisibility(View.GONE)
        except Exception:
            pass

    def _hide_hint_now(self):
        def _ui():
            try:
                self._hide_hint_on_fragment(self._get_current_dialogs_fragment())
            except Exception:
                pass
        try:
            from android_utils import run_on_ui_thread
            run_on_ui_thread(_ui)
        except Exception:
            pass

    def _show_hint_on_fragment(self, fragment):
        try:
            if self._stopped or not self._is_main_dialogs_screen(fragment):
                return
            if self._is_globally_dismissed() or self._is_globally_subscribed():
                self._hide_hint_on_fragment(fragment)
                return
            from hook_utils import get_private_field
            from android.view import View
            top_panel = get_private_field(fragment, "topPanelLayout")
            if top_panel is None:
                return

            cell = None
            try:
                cell = top_panel.findViewWithTag(self.HINT_TAG)
            except Exception:
                cell = None

            if cell is not None:
                try:
                    if cell.getVisibility() == View.VISIBLE:
                        return
                except Exception:
                    pass

            if cell is None:
                from hook_utils import find_class
                from android_utils import OnClickListener
                hint_cls = find_class("org.telegram.ui.Cells.DialogsHintCell")
                if hint_cls is None:
                    return
                ctx = top_panel.getContext()
                if ctx is None:
                    return
                cell = hint_cls(ctx)
                try:
                    cell.setTag(self.HINT_TAG)
                except Exception:
                    pass
                try:
                    from org.telegram.ui.ActionBar import Theme
                    cell.setBackground(Theme.getSelectorDrawable(False))
                except Exception:
                    pass
                top_panel.addView(cell)

            title = self.tr("hint_title")
            sub = self.tr("hint_subtitle")
            try:
                cell.setText(title, sub, False, False)
            except Exception:
                try:
                    cell.setText(title, sub)
                except Exception:
                    pass

            from android_utils import OnClickListener
            links = self._get_links()
            url = str(links.get("channel_url") or "https://t.me/MaxExteraPlugins")

            def _on_click(v):
                self._recheck_on_resume = True
                self._open_url(url, v)

            def _on_close(v):
                self._dismiss_hint_forever(top_panel, cell)

            cell.setOnClickListener(OnClickListener(_on_click))
            try:
                cell.setOnCloseListener(OnClickListener(_on_close))
            except Exception:
                pass
            try:
                cell.updateColors()
            except Exception:
                pass
            try:
                if hasattr(top_panel, "setViewVisible"):
                    top_panel.setViewVisible(cell, True)
                else:
                    cell.setVisibility(View.VISIBLE)
            except Exception:
                pass
        except Exception:
            pass

    def _check_initial_subscription_flow(self):
        def flow():
            try:
                if self._stopped or self._is_globally_dismissed() or self._is_globally_subscribed():
                    return
                if self.is_subscribed():
                    self._set_g_bool("sub_was_subscribed", True)
                    try:
                        self.plugin.set_setting("was_subscribed", True)
                    except Exception:
                        pass
                    self._unhook_dialogs()
                    return
                if self._stopped or self._is_globally_dismissed():
                    return
                self._not_sub_verified = True
                def _ui():
                    try:
                        if self._stopped or self._is_globally_dismissed() or self._is_globally_subscribed():
                            return
                        frag = self._get_current_dialogs_fragment()
                        if frag is not None:
                            self._show_hint_on_fragment(frag)
                    except Exception:
                        pass
                from android_utils import run_on_ui_thread
                run_on_ui_thread(_ui)
            except Exception:
                pass
        from client_utils import run_on_queue, EXTERNAL_NETWORK_QUEUE
        run_on_queue(flow, EXTERNAL_NETWORK_QUEUE, 1500)



class NotificationCenterPlugin(BasePlugin):

    def on_app_event(self, event_type):
        if hasattr(self, "_author_helper"):
            self._author_helper.on_event(event_type)

    def __init__(self):
        super().__init__()
        self._pill_registered = False
        self._pill_hooks_installed = False
        self._active_pills = weakref.WeakSet()
        self._pill_tag_key = jint(0x4E43)
        self._nav_tab = None
        self._bridge = None
        self._dex_listener = None
        self._sliding_open = False
        self._injected_btn = None
        self._home_fragment_ref = None
        self._unloaded = False
        self.PillRegistry = find_class("com.exteragram.messenger.pillstack.core.PillRegistry")
        self.PillInfo = find_class("com.exteragram.messenger.pillstack.core.PillRegistry$PillInfo")
        self.PillCreator = find_class("com.exteragram.messenger.pillstack.core.PillRegistry$PillCreator")
        self.PillStackConfig = find_class("com.exteragram.messenger.pillstack.core.PillStackConfig")
        self.WeatherPill = find_class("com.exteragram.messenger.pillstack.ui.pills.weather.WeatherPill")
        self.Browser = find_class("org.telegram.messenger.browser.Browser")

    def _detect_lang(self):
        try:
            code = str(Locale.getDefault().getLanguage()).lower()
            if code in ("ru", "be", "kk"):
                return "ru"
        except Exception:
            pass
        return "en"

    def _t(self, key):
        lang_idx = self.get_setting("language", 0)
        if lang_idx == 0:
            lang = self._detect_lang()
        elif lang_idx == 1:
            lang = "en"
        elif lang_idx == 2:
            lang = "ru"
        else:
            lang = self._detect_lang()
        strings = STRINGS.get(lang, STRINGS["en"])
        return strings.get(key, STRINGS["en"].get(key, key))

    def _plural_notif(self, count):
        lang_idx = self.get_setting("language", 0)
        if lang_idx == 0:
            lang = self._detect_lang()
        elif lang_idx == 1:
            lang = "en"
        elif lang_idx == 2:
            lang = "ru"
        else:
            lang = self._detect_lang()
        if lang == "ru":
            n = abs(count) % 100
            n1 = n % 10
            if 11 <= n <= 19:
                return self._t("notification_many")
            elif n1 == 1:
                return self._t("notification_1")
            elif 2 <= n1 <= 4:
                return self._t("notification_few")
            else:
                return self._t("notification_many")
        else:
            return self._t("notification_1") if count == 1 else self._t("notification_many")

    def _timestamp_text(self, ts):
        diff = time.time() - ts
        if diff < 60:
            return self._t("just_now")
        elif diff < 3600:
            return self._t("min_ago").format(int(diff // 60))
        elif diff < 86400:
            return self._t("hours_ago").format(int(diff // 3600))
        else:
            return self._t("days_ago").format(int(diff // 86400))

    def on_plugin_load(self):
        self._unloaded = False
        self._author_helper = AuthorChannelHelper(self, icon_sticker=globals().get("__icon__", "MaxExteraPluginsStickers/1"))
        self._author_helper.on_load()
        if self.get_setting("show_in_drawer", True):
            self._add_drawer_item()

        def _bg_load():
            if getattr(self, "_unloaded", False):
                return
            try:
                self._load_dex()
            except Exception:
                pass

        threading.Thread(target=_bg_load, daemon=True, name="NC-init").start()
        try:
            dialogs_clazz = find_class("org.telegram.ui.DialogsActivity")
            if dialogs_clazz:
                try:
                    self.hook_all_methods(dialogs_clazz, "createView", DialogsCreateViewHook(self))
                except:
                    pass
                try:
                    self.hook_all_methods(dialogs_clazz, "onResume", NotificationCenterActionBarHook(self))
                except:
                    pass
                try:
                    self.hook_all_methods(dialogs_clazz, "onBecomeFullyVisible", DialogsFullyVisibleHook(self))
                except:
                    pass
        except:
            pass
        try:
            rsc_clazz = find_class("org.telegram.ui.RightSlidingDialogContainer")
            if rsc_clazz:
                self.hook_all_methods(rsc_clazz, "presentFragment", SlidingPresentHook(self))
                self.hook_all_methods(rsc_clazz, "finishPreview", SlidingFinishPreviewHook(self))
        except:
            pass
        try:
            mta_clazz = find_class("org.telegram.ui.MainTabsActivity")
            if mta_clazz:
                self.hook_all_methods(mta_clazz, "createView", NavTabHook(self))
                self.hook_all_methods(mta_clazz, "onResume", NavTabHook(self))
        except:
            pass
        self._hook_process_new_messages()
        self._hook_send_message()
        self._hook_reactions()
        self._inject_icon_now()
        if self.get_setting("show_in_navbar", True):
            self._inject_nav_button_now()
        self._push_dex_settings()
        try:
            _acc = UserConfig.selectedAccount
            _aa = self.get_setting("auto_archive", True)
            _aar = self.get_setting("auto_archive_replied", False)
            if _aa or _aar:
                _run_archiving(_acc, _aa, _aar)
        except Exception:
            pass
        self._sync_to_dex()

    # ---- dex bridge (chat-style screen) ----

    def _load_dex(self):
        try:
            bridge = DexBridge()
            bridge.load()
            self._bridge = bridge
            self._dex_listener = self._make_dex_listener()
            self._bridge.methods["setDataListenerProxy"].invoke(None, self._dex_listener)
            self.log("NC: dex module loaded")
        except Exception as e:
            self._bridge = None
            self._dex_listener = None
            self.log(f"NC: dex module load failed: {e}")

    def _make_dex_listener(self):
        handler_cls = jclass("java.lang.reflect.InvocationHandler")
        plugin = self

        class Handler(dynamic_proxy(handler_cls)):
            def __init__(self):
                super().__init__()

            def invoke(self, proxy, method, args):
                try:
                    if str(method.getName()) == "onItemsChanged":
                        plugin._on_dex_data_changed()
                except Exception:
                    pass
                return None

        return Handler()

    def _push_dex_settings(self):
        if self._bridge is None:
            return
        try:
            self._bridge.call("applySettings", json.dumps({
                "confirm_clear": bool(self.get_setting("confirm_clear", True)),
            }))
        except Exception as e:
            self.log(f"NC: push dex settings failed: {e}")

    def _sync_to_dex(self):
        if self._bridge is None or not self._bridge.loaded:
            return
        try:
            account = UserConfig.selectedAccount
            with _lock:
                notifs = _load_notifications(account)
            arr = []
            for n in notifs:
                arr.append({
                    "dialog_id": int(n.get("dialog_id", 0)),
                    "sender_id": int(n.get("from_id", 0)),
                    "msg_id": int(n.get("msg_id", 0)),
                    "date": int(n.get("timestamp", 0)),
                    "sender_name": n.get("sender_name", "") or "",
                    "text": n.get("text", "") or "",
                    "mention": n.get("type") == "mention",
                })
            self._bridge.call("applyData", json.dumps(arr))
        except Exception as e:
            self.log(f"NC: dex sync failed: {e}")

    def _on_dex_data_changed(self):
        try:
            if self._bridge is None or not self._bridge.loaded:
                return
            account = UserConfig.selectedAccount
            raw = self._bridge.call("getDataJson")
            if raw is None:
                return
            items = json.loads(str(raw))
            out = []
            for it in items:
                out.append({
                    "msg_id": int(it.get("msg_id", 0)),
                    "dialog_id": int(it.get("dialog_id", 0)),
                    "from_id": int(it.get("sender_id", 0)),
                    "sender_name": it.get("sender_name", "") or "",
                    "text": it.get("text", "") or "",
                    "type": "mention" if it.get("mention") else "reply",
                    "timestamp": int(it.get("date", 0)),
                })
            with _lock:
                _save_notifications(account, out)
            self._update_all_pills()
        except Exception as e:
            self.log(f"NC: dex data changed failed: {e}")

    def _open_dex_screen(self):
        try:
            account = UserConfig.selectedAccount
            auto_archive = self.get_setting("auto_archive", True)
            auto_archive_replied = self.get_setting("auto_archive_replied", False)
            if auto_archive or auto_archive_replied:
                _run_archiving(account, auto_archive, auto_archive_replied)
        except Exception:
            pass
        self._sync_to_dex()
        if self._bridge is not None and self._bridge.loaded:
            self._bridge.call("openScreen")
        else:
            self._show_center()
        if self._pill_supported():
            if self.get_setting("pill_enabled", False):
                self._register_nc_pill()

    def _hook_process_new_messages(self):
        try:
            nc_cls = find_class("org.telegram.messenger.NotificationsController")
            if nc_cls is None:
                return
            hook = ProcessNewMessagesHook(self)
            for m in nc_cls.getClass().getDeclaredMethods():
                if m.getName() == "processNewMessages":
                    m.setAccessible(True)
                    self.hook_method(m, hook)
                    break
        except:
            pass

    def _hook_send_message(self):
        send_hook = ChatActivitySendHook(self)
        hide_hook = HideFieldPanelHook(self)
        try:
            chat_activity_cls = find_class("org.telegram.ui.ChatActivity")
            if chat_activity_cls is not None:
                for name in ["sendMedia"]:
                    try:
                        self.hook_all_methods(chat_activity_cls, name, send_hook)
                    except:
                        pass
                for name in ["hideFieldPanel", "showFieldPanel"]:
                    try:
                        self.hook_all_methods(chat_activity_cls, name, hide_hook)
                    except:
                        pass
        except:
            pass

        class EnterViewSendHook:
            def __init__(hook_self, plugin):
                hook_self.plugin = plugin

            def before_hooked_method(hook_self, param):
                try:
                    enter_view = param.thisObject
                    for field in ["delegate", "parentFragment"]:
                        try:
                            obj = get_private_field(enter_view, field)
                            if obj is not None:
                                hook_self.plugin._track_reply_from_chat_activity(obj)
                        except:
                            pass
                except:
                    pass

        try:
            enter_view_cls = find_class("org.telegram.ui.Components.ChatActivityEnterView")
            if enter_view_cls is not None:
                ev_hook = EnterViewSendHook(self)
                try:
                    self.hook_all_methods(enter_view_cls, "sendMessage", ev_hook)
                except:
                    pass
        except:
            pass

    def _hook_reactions(self):
        hook = ReactionSendHook(self)
        try:
            cls = find_class("org.telegram.messenger.SendMessagesHelper")
            if cls is not None:
                try:
                    self.hook_all_methods(cls, "sendReaction", hook)
                except:
                    pass
        except:
            pass
        try:
            chat_cls = find_class("org.telegram.ui.ChatActivity")
            if chat_cls is not None:
                try:
                    self.hook_all_methods(chat_cls, "selectReaction", hook)
                except:
                    pass
        except:
            pass

    def _track_reply_from_chat_activity(self, chat_activity):
        try:
            if not self.get_setting("auto_archive_replied", False):
                return
            if chat_activity is None:
                return

            replying_msg = None
            for field_name in ["replyingMessageObject", "replyMessageObject"]:
                try:
                    replying_msg = get_private_field(chat_activity, field_name)
                    if replying_msg is not None:
                        break
                except:
                    pass
            if replying_msg is None:
                return

            msg_id = None
            try:
                msg_id = replying_msg.getId()
            except:
                pass

            if msg_id is None or msg_id == 0:
                try:
                    msg_id = get_private_field(replying_msg, "id")
                except:
                    pass

            if msg_id is None or msg_id == 0:
                try:
                    owner = get_private_field(replying_msg, "messageOwner")
                    if owner is not None:
                        msg_id = getattr(owner, "id", 0)
                except:
                    pass

            if msg_id is None or msg_id == 0:
                return

            dialog_id = 0
            try:
                did = replying_msg.getDialogId()
                if did:
                    dialog_id = int(did)
            except:
                pass
            if dialog_id == 0:
                try:
                    did = chat_activity.getDialogId()
                    if did:
                        dialog_id = int(did)
                except:
                    pass

            account = UserConfig.selectedAccount
            with _lock:
                replied_set = _load_replied(account)
                replied_set.add(_replied_key(dialog_id, msg_id))
                if len(replied_set) > 1000:
                    replied_list = list(replied_set)
                    replied_set = set(replied_list[-1000:])
                _save_replied(account, replied_set)
            try:
                auto_archive = self.get_setting("auto_archive", True)
                auto_archive_replied = self.get_setting("auto_archive_replied", False)
                if auto_archive_replied:
                    _run_archiving(account, auto_archive, auto_archive_replied)
                    run_on_ui_thread(self._sync_to_dex, 0)
                    run_on_ui_thread(self._update_nav_badge, 0)
                    self._update_all_pills()
            except:
                pass
        except:
            pass

    def on_plugin_unload(self):
        self._unloaded = True
        if hasattr(self, "_author_helper"):
            self._author_helper.on_unload()
        self._remove_nav_tab()
        self._remove_actionbar_icon()
        if self._bridge is not None:
            self._bridge.unload()
            self._bridge = None
            self._dex_listener = None
        self._injected_btn = None
        self._home_fragment_ref = None
        self._active_pills.clear()

    def _pill_supported(self):
        try:
            return self.PillRegistry is not None and self.PillInfo is not None and self.WeatherPill is not None
        except:
            return False

    def _register_nc_pill(self):
        if not self._pill_supported():
            return
        if self._pill_registered:
            return

        plugin = self

        class NCPillCreator(dynamic_proxy(plugin.PillCreator)):
            def __init__(self):
                super().__init__()

            def create(self, context, resourcesProvider):
                try:
                    pill = plugin.WeatherPill(context, resourcesProvider)
                    pill.setTag(NC_PILL_TAG)
                    plugin._active_pills.add(pill)
                    plugin._apply_nc_pill_ui(pill)
                    return pill
                except Exception as e:
                    return None

        try:
            info = self.PillInfo(
                jint(NC_PILL_ID),
                "Notification Center",
                jint(R_tg.drawable.msg_notifications),
                jint(-11565578),
                jint(-13276952),
                NCPillCreator()
            )
            self.PillRegistry.register(info)
            self._install_nc_pill_hooks()
            self._ensure_nc_pill_visible()
            self._pill_registered = True
        except Exception as e:
            self._pill_registered = False

    def _install_nc_pill_hooks(self):
        if self._pill_hooks_installed or not self.WeatherPill:
            return
        plugin = self

        class NCGetIdHook(MethodHook):
            def before_hooked_method(self, param):
                try:
                    tag = param.thisObject.getTag()
                    if tag == NC_PILL_TAG:
                        plugin._active_pills.add(param.thisObject)
                        param.setResult(jint(NC_PILL_ID))
                except:
                    pass

        class NCInteractionHook(MethodHook):
            def before_hooked_method(self, param):
                try:
                    tag = param.thisObject.getTag()
                    if tag != NC_PILL_TAG:
                        return
                    plugin._active_pills.add(param.thisObject)
                    method_name = param.method.getName()
                    if method_name == "onPillClicked":
                        plugin._show_center()
                        param.setResult(None)
                    elif method_name == "onPillLongClicked":
                        plugin._show_center()
                        param.setResult(True)
                    elif method_name in ["onUpdateData", "setData"]:
                        plugin._apply_nc_pill_ui(param.thisObject)
                        param.setResult(None)
                except:
                    pass

        methods_to_hook = {
            "getPillId": NCGetIdHook(),
            "onPillClicked": NCInteractionHook(),
            "onPillLongClicked": NCInteractionHook(),
            "onUpdateData": NCInteractionHook(),
            "setData": NCInteractionHook(),
        }

        hooked = set()
        try:
            for m in self.WeatherPill.getClass().getDeclaredMethods():
                name = m.getName()
                if name in methods_to_hook and name not in hooked:
                    m.setAccessible(True)
                    self.hook_method(m, methods_to_hook[name])
                    hooked.add(name)
        except:
            pass
        try:
            for m in self.WeatherPill.getClass().getMethods():
                name = m.getName()
                if name in methods_to_hook and name not in hooked:
                    m.setAccessible(True)
                    self.hook_method(m, methods_to_hook[name])
                    hooked.add(name)
        except:
            pass

        self._pill_hooks_installed = True

    def _get_active_pills(self):
        try:
            return self.PillStackConfig.getActivePills()
        except:
            try:
                return self.PillStackConfig.activePills
            except:
                return None

    def _ensure_nc_pill_visible(self):
        try:
            active = self._get_active_pills()
            if active is None:
                return
            for i in range(active.size()):
                if int(active.get(i)) == NC_PILL_ID:
                    return
            active.add(jint(NC_PILL_ID))
            self.PillStackConfig.savePillsLayout()
            run_on_ui_thread(self.PillStackConfig.notifySettingsChanged)
        except:
            pass

    def _apply_nc_pill_ui(self, pill):
        try:
            account = UserConfig.selectedAccount
            with _lock:
                notifs = _load_notifications(account)
            count = len(notifs)
            text_view = get_private_field(pill, "textView")
            if text_view:
                label = self._t("pill_1") if count == 1 else self._t("pill_many")
                text_view.setText(f"{count} {label}")
            icon_view = get_private_field(pill, "iconView")
            if icon_view:
                try:
                    icon_view.setImageResource(R_tg.drawable.msg_notifications)
                except:
                    pass
        except:
            pass

    def _update_all_pills(self):
        try:
            self._update_nav_badge()
            self._sync_to_dex()
            for pill in list(self._active_pills):
                try:
                    self._apply_nc_pill_ui(pill)
                except:
                    pass
        except:
            pass

    def _is_main_dialogs_screen(self, fragment):
        try:
            if fragment is None:
                return False
            class_name = fragment.getClass().getName()
            if class_name != "org.telegram.ui.DialogsActivity":
                return False
            try:
                folder_id = get_private_field(fragment, "folderId")
                if folder_id is not None and int(folder_id) != 0:
                    return False
            except:
                pass
            try:
                only_select = get_private_field(fragment, "onlySelect")
                if only_select is not None and bool(only_select):
                    return False
            except:
                pass
            return True
        except:
            return False

    def _has_nc_button(self, menu):
        for i in range(menu.getChildCount()):
            child = menu.getChildAt(i)
            try:
                tag = child.getTag()
                if tag is not None and int(tag) == NC_BUTTON_ID:
                    return True
            except:
                continue
        return False

    def _on_sliding_opened(self):
        self._sliding_open = True
        try:
            btn = self._injected_btn
            if btn is not None:
                btn.setVisibility(View.GONE)
        except:
            pass
        self._start_sliding_watcher()

    def _on_sliding_closed(self):
        self._sliding_open = False
        self._start_sliding_watcher()

    def _start_sliding_watcher(self):
        plugin = self

        def watch():
            if getattr(plugin, "_unloaded", False):
                plugin._sliding_open = False
                return
            frag = plugin._home_fragment_ref
            if frag is None:
                plugin._sliding_open = False
                return
            if _has_sliding_fragment(frag):
                plugin._sliding_open = True
                try:
                    btn = plugin._injected_btn
                    if btn is not None:
                        btn.setVisibility(View.GONE)
                except:
                    pass
                run_on_ui_thread(watch, 300)
            else:
                plugin._sliding_open = False
                try:
                    btn = plugin._injected_btn
                    if btn is not None and plugin.get_setting("show_in_actionbar", False):
                        btn.setVisibility(View.VISIBLE)
                except:
                    pass

        run_on_ui_thread(watch, 350)

    def _add_icon_to_fragment(self, fragment):
        try:
            if not self.get_setting("show_in_actionbar", False):
                return True
            if not self._is_main_dialogs_screen(fragment):
                return False
            actionBar = fragment.getActionBar()
            if not actionBar:
                return False
            menu = actionBar.createMenu()
            if menu is None:
                return False
            existing = menu.getItem(NC_BUTTON_ID)
            if existing is not None:
                self._injected_btn = existing
                self._home_fragment_ref = fragment
                if self._sliding_open:
                    existing.setVisibility(View.GONE)
                return True
            R_drawable = jclass("org.telegram.messenger.R$drawable")
            icon_res = getattr(R_drawable, "msg_notifications", getattr(R_drawable, "msg_markread", 0))
            item = menu.addItem(NC_BUTTON_ID, icon_res)
            menu.removeView(item)
            idx = max(0, menu.getChildCount() - 1)
            menu.addView(item, idx)
            item.setOnClickListener(OnClickListener(lambda v: self._show_center()))
            self._injected_btn = item
            self._home_fragment_ref = fragment
            if self._sliding_open:
                item.setVisibility(View.GONE)
            return True
        except:
            return False

    def _remove_actionbar_icon(self):
        btn = self._injected_btn
        self._injected_btn = None
        if btn is None:
            return

        def do_remove():
            try:
                parent = btn.getParent()
                if parent is not None:
                    parent.removeView(btn)
            except:
                pass

        run_on_ui_thread(do_remove)

    def _on_actionbar_toggle(self, enabled):
        if enabled:
            self._inject_icon_now()
        else:
            self._remove_actionbar_icon()

    def _inject_icon_now(self):
        plugin = self

        def do_inject():
            if getattr(plugin, "_unloaded", False):
                return
            try:
                fragment = get_last_fragment()
                if fragment is None:
                    return
                if not plugin._is_main_dialogs_screen(fragment):
                    return
                plugin._add_icon_to_fragment(fragment)
            except:
                pass

        run_on_ui_thread(do_inject, 500)

    # ---- bottom navigation bar button ----

    def _inject_nav_button_now(self, attempt=0):
        if getattr(self, "_unloaded", False) or attempt > 25:
            return

        def try_inject():
            if getattr(self, "_unloaded", False):
                return
            fragment = None
            try:
                fragment = get_last_fragment()
            except:
                pass
            if fragment is not None and str(fragment.getClass().getName()) == "org.telegram.ui.MainTabsActivity":
                if self._inject_nav_tab(fragment):
                    return
            run_on_ui_thread(lambda: self._inject_nav_button_now(attempt + 1), 400)

        run_on_ui_thread(try_inject, 250 if attempt == 0 else 0)

    def _find_nav_tab(self, tabs_view):
        try:
            for i in range(tabs_view.getChildCount()):
                child = tabs_view.getChildAt(i)
                if child is None:
                    continue
                tag = child.getTag()
                if tag is not None and str(tag) == NC_NAV_TAB_TAG:
                    return child
        except:
            pass
        return None

    def _inject_nav_tab(self, activity):
        try:
            if not self.get_setting("show_in_navbar", True):
                return False
            if activity is None:
                return False
            if str(activity.getClass().getName()) != "org.telegram.ui.MainTabsActivity":
                return False
            tabs_view = get_private_field(activity, "tabsView")
            if tabs_view is None:
                return False
            existing = self._find_nav_tab(tabs_view)
            if existing is not None:
                # Tab survived a plugin reload - rebind handler/text so it
                # points at the fresh plugin instance.
                self._nav_tab = existing
                try:
                    existing.setText(self._t("notifications_tab"))
                    existing.setOnClickListener(OnClickListener(lambda v: self._open_dex_screen()))
                except Exception as e:
                    self.log(f"NC: nav tab rebind failed: {e}")
                self._update_nav_badge()
                return True
            glass_tab_view = jclass("org.telegram.ui.Components.glass.GlassTabView")
            tab_animation = jclass("org.telegram.ui.Components.glass.GlassTabView$TabAnimation")
            tab = glass_tab_view.createMainNavigationTab(
                activity.getContext(),
                activity.getResourceProvider(),
                tab_animation.REPLIES,
                jint(R_tg.string.Feed),
            )
            tab.setText(self._t("notifications_tab"))
            tab.setTag(NC_NAV_TAB_TAG)
            tab.setOnClickListener(OnClickListener(lambda v: self._open_dex_screen()))
            tabs_view.addTabToIgnoreClick(tab)
            tabs_view.addView(tab, jint(0))
            tabs_view.setViewVisible(tab, True, False)
            self._nav_tab = tab
            self._update_nav_badge()
            self.log("NC: nav tab injected")
            return True
        except Exception as e:
            self.log(f"NC: inject nav tab failed: {e}")
            return False

    def _remove_nav_tab(self):
        self._nav_tab = None
        try:
            fragment = get_last_fragment()
            if fragment is None or str(fragment.getClass().getName()) != "org.telegram.ui.MainTabsActivity":
                return
            tabs_view = get_private_field(fragment, "tabsView")
            if tabs_view is None:
                return
            tab = self._find_nav_tab(tabs_view)
            if tab is not None:
                tabs_view.removeView(tab)
        except:
            pass

    def _update_nav_badge(self):
        try:
            tab = getattr(self, "_nav_tab", None)
            if tab is None:
                return
            with _lock:
                count = len(_load_notifications(UserConfig.selectedAccount))
            if count > 0:
                tab.setCounter(str(count), False, True)
            else:
                tab.setCounter(None, False, True)
        except:
            pass

    def _on_navbar_toggle(self, enabled):
        if enabled:
            self._inject_nav_button_now()
        else:
            self._remove_nav_tab()

    def _on_confirm_clear_change(self, enabled):
        self._push_dex_settings()

    def _add_drawer_item(self):
        self.add_menu_item(MenuItemData(
            menu_type=MenuItemType.DRAWER_MENU,
            text=self._t("notification_center"),
            on_click=self._on_nc_drawer_click,
            icon="msg_notifications",
            item_id="nc_drawer_btn"
        ))

    def _remove_drawer_item(self):
        self.remove_menu_item("nc_drawer_btn")

    def _on_drawer_toggle(self, enabled):
        if enabled:
            self._add_drawer_item()
        else:
            self._remove_drawer_item()

    def _on_nc_drawer_click(self, context):
        self._show_center()

    def _on_settings_open_click(self, view):
        self._show_center()

    def _on_add_to_pill_stack(self, view):
        if not self._pill_supported():
            missing = []
            if not self.PillRegistry:
                missing.append("PillRegistry")
            if not self.PillInfo:
                missing.append("PillInfo")
            if not self.PillCreator:
                missing.append("PillCreator")
            if not self.WeatherPill:
                missing.append("WeatherPill")
            BulletinHelper.show_error(self._t("pill_unavailable").format(", ".join(missing)))
            return
        if self._pill_registered:
            BulletinHelper.show_info(self._t("pill_already"))
            return
        self.set_setting("pill_enabled", True)
        self._register_nc_pill()

    def _open_url_internal(self, url):
        def handler(view):
            try:
                if self.Browser is not None:
                    context = view.getContext()
                    self.Browser.openUrl(context, url, True, True)
                else:
                    from android.content import Intent
                    from android.net import Uri
                    intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
                    ctx = view.getContext()
                    ctx.startActivity(intent)
            except:
                try:
                    from android.content import Intent
                    from android.net import Uri
                    intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
                    ctx = view.getContext()
                    ctx.startActivity(intent)
                except:
                    BulletinHelper.show_error(self._t("link_error"))
        return handler

    def _build_notification_view(self, context, notifications, dialog_ref, scroll_ref, is_archive=False, count_badge_ref=None):
        account = UserConfig.selectedAccount
        mc = MessagesController.getInstance(account)
        pal = _M3Palette.resolve(context)
        dp = AndroidUtilities.dp

        if count_badge_ref is not None and count_badge_ref[0] is not None:
            try:
                count_badge_ref[0].setText(str(len(notifications)))
            except Exception:
                pass

        root = LinearLayout(context)
        root.setOrientation(LinearLayout.VERTICAL)
        root.setClipToPadding(False)
        root.setPadding(dp(14), dp(8), dp(14), dp(12))

        if not notifications:
            empty_card = LinearLayout(context)
            empty_card.setOrientation(LinearLayout.VERTICAL)
            empty_card.setGravity(Gravity.CENTER_HORIZONTAL)
            empty_card.setBackground(_m3_shape(pal.surfaceContainerLow, 24, 24))
            empty_card.setPadding(dp(24), dp(36), dp(24), dp(36))

            badge = TextView(context)
            badge.setText("📭" if is_archive else "🔔")
            badge.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 22)
            badge.setGravity(Gravity.CENTER)
            badge.setBackground(_m3_shape(pal.secondaryContainer, 999, 999))
            empty_card.addView(badge, LayoutHelper.createLinear(52, 52, Gravity.CENTER_HORIZONTAL, 0, 0, 0, 14))

            empty = TextView(context)
            if is_archive:
                empty.setText(self._t("archive_empty"))
            else:
                empty.setText(self._t("no_notifications"))
            empty.setTextColor(pal.onSurfaceVariant)
            empty.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14.5)
            empty.setLineSpacing(float(dp(3)), 1.0)
            empty.setGravity(Gravity.CENTER)
            empty_card.addView(empty, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT))

            root.addView(empty_card, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT, 0, 8, 0, 8))
            return root

        grouped = {}
        order = []
        for n in notifications:
            did = n.get("dialog_id", 0)
            if did not in grouped:
                grouped[did] = []
                order.append(did)
            grouped[did].append(n)

        for dialog_id in order:
            self._add_dialog_group(
                context, root, dialog_id, grouped[dialog_id], mc, account,
                dialog_ref, scroll_ref, is_archive, pal=pal, count_badge_ref=count_badge_ref
            )

        return root

    def _add_dialog_group(self, context, parent, dialog_id, items, mc, account, dialog_ref, scroll_ref, is_archive=False, pal=None, count_badge_ref=None):
        if pal is None:
            pal = _M3Palette.resolve(context)
        dp = AndroidUtilities.dp

        container = LinearLayout(context)
        container.setOrientation(LinearLayout.VERTICAL)
        container.setBackground(_m3_shape(pal.surfaceContainerLow, 20, 20))

        header_row = LinearLayout(context)
        header_row.setOrientation(LinearLayout.HORIZONTAL)
        header_row.setGravity(Gravity.CENTER_VERTICAL)
        header_row.setPadding(dp(14), dp(12), dp(12), dp(12))
        header_row.setBackground(_m3_ripple(0x00000000, pal.rippleOnSurface, 20, 20))
        header_row.setClickable(True)
        header_row.setFocusable(True)

        avatar_view = BackupImageView(context)
        avatar_view.setRoundRadius(dp(21))
        avatar_drawable = AvatarDrawable()

        is_user = dialog_id > 0
        title_text = ""
        if is_user:
            user = mc.getUser(dialog_id)
            if user is not None:
                title_text = _get_user_name(user, self._t("unknown"))
                avatar_drawable.setInfo(account, user)
                avatar_view.setForUserOrChat(user, avatar_drawable)
            else:
                title_text = f"{self._t('user_prefix')} {dialog_id}"
                avatar_drawable.setInfo(0, "", "")
                avatar_view.setImageDrawable(avatar_drawable)
        else:
            chat = mc.getChat(-dialog_id)
            if chat is not None:
                title_text = _get_chat_title(chat, self._t("unknown_chat"))
                avatar_drawable.setInfo(account, chat)
                avatar_view.setForUserOrChat(chat, avatar_drawable)
            else:
                title_text = f"{self._t('chat_prefix')} {dialog_id}"
                avatar_drawable.setInfo(0, "", "")
                avatar_view.setImageDrawable(avatar_drawable)

        header_row.addView(avatar_view, LayoutHelper.createLinear(42, 42, Gravity.CENTER_VERTICAL, 0, 0, 12, 0))

        title_container = LinearLayout(context)
        title_container.setOrientation(LinearLayout.VERTICAL)
        title_container.setGravity(Gravity.CENTER_VERTICAL)

        title_tv = TextView(context)
        title_tv.setText(title_text)
        title_tv.setTextColor(pal.onSurface)
        title_tv.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 15)
        title_tv.setTypeface(Typeface.DEFAULT_BOLD)
        title_tv.setSingleLine(True)
        title_tv.setEllipsize(TextUtils.TruncateAt.END)
        title_container.addView(title_tv, LayoutHelper.createLinear(WRAP_CONTENT, WRAP_CONTENT))

        count_label = self._plural_notif(len(items))
        count_tv = TextView(context)
        count_tv.setText(f"{len(items)} {count_label}")
        count_tv.setTextColor(pal.onSecondaryContainer)
        count_tv.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11.5)
        count_tv.setTypeface(Typeface.DEFAULT_BOLD)
        count_tv.setPadding(dp(8), dp(2), dp(8), dp(2))
        count_tv.setBackground(_m3_shape(pal.secondaryContainer, 999, 999))
        title_container.addView(count_tv, LayoutHelper.createLinear(WRAP_CONTENT, WRAP_CONTENT, 0, 4, 0, 0))

        header_row.addView(title_container, LayoutHelper.createLinear(0, WRAP_CONTENT, 1.0))

        del_group_btn = TextView(context)
        del_group_btn.setText("✕")
        del_group_btn.setAllCaps(False)
        del_group_btn.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13)
        del_group_btn.setTextColor(pal.onSurfaceVariant)
        del_group_btn.setGravity(Gravity.CENTER)
        del_group_btn.setBackground(_m3_ripple(pal.surfaceContainerHigh, pal.rippleOnSurface, 999, 999))
        del_group_btn.setClickable(True)
        del_group_btn.setFocusable(True)

        d_id = int(dialog_id)
        d_is_archive = is_archive

        def on_del_group(v):
            _m3_haptic(v)
            self._delete_dialog_notifications(d_id, scroll_ref, dialog_ref, d_is_archive, count_badge_ref=count_badge_ref)

        del_group_btn.setOnClickListener(OnClickListener(on_del_group))
        header_row.addView(del_group_btn, LayoutHelper.createLinear(32, 32, Gravity.CENTER_VERTICAL, 6, 0, 4, 0))

        is_expanded = int(dialog_id) in _get_expanded_set(is_archive)

        arrow = TextView(context)
        arrow.setText("▲" if is_expanded else "▼")
        arrow.setTextColor(pal.primary if is_expanded else pal.onSurfaceVariant)
        arrow.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12)
        arrow.setGravity(Gravity.CENTER)
        header_row.addView(arrow, LayoutHelper.createLinear(28, 28, Gravity.CENTER_VERTICAL, 0, 0, 0, 0))

        container.addView(header_row, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT))

        messages_container = LinearLayout(context)
        messages_container.setOrientation(LinearLayout.VERTICAL)
        messages_container.setVisibility(View.VISIBLE if is_expanded else View.GONE)
        messages_container.setPadding(dp(10), dp(2), dp(10), dp(10))

        for item in items:
            msg_row = self._build_message_row(
                context, item, dialog_ref, scroll_ref, is_archive,
                pal=pal, count_badge_ref=count_badge_ref
            )
            messages_container.addView(msg_row, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT, 0, 0, 0, 6))

        container.addView(messages_container, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT))

        def toggle_click(v):
            _m3_haptic(v)
            if messages_container.getVisibility() == View.GONE:
                messages_container.setVisibility(View.VISIBLE)
                arrow.setText("▲")
                arrow.setTextColor(pal.primary)
                _get_expanded_set(is_archive).add(int(dialog_id))
            else:
                messages_container.setVisibility(View.GONE)
                arrow.setText("▼")
                arrow.setTextColor(pal.onSurfaceVariant)
                _get_expanded_set(is_archive).discard(int(dialog_id))

        header_row.setOnClickListener(OnClickListener(toggle_click))

        parent.addView(container, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT, 0, 0, 0, 10))

    def _build_message_row(self, context, item, dialog_ref, scroll_ref, is_archive=False, pal=None, count_badge_ref=None):
        if pal is None:
            pal = _M3Palette.resolve(context)
        dp = AndroidUtilities.dp

        outer = LinearLayout(context)
        outer.setOrientation(LinearLayout.HORIZONTAL)
        outer.setGravity(Gravity.CENTER_VERTICAL)
        outer.setPadding(dp(12), dp(10), dp(10), dp(10))
        outer.setBackground(_m3_shape(pal.surfaceContainer, 16, 16))

        cached_mo = None
        try:
            account = UserConfig.selectedAccount
            mc = MessagesController.getInstance(account)
            from_id = int(item.get("from_id", 0) or 0)
            dialog_id = int(item.get("dialog_id", 0) or 0)
            msg_id = int(item.get("msg_id", 0) or 0)
            if self._bridge is not None and self._bridge.loaded and msg_id:
                jlong_did = jclass("java.lang.Long").valueOf(dialog_id)
                cached_mo = self._bridge.call("getCachedMessageObject", jint(account), jlong_did, jint(msg_id))
        except Exception:
            cached_mo = None

        try:
            account = UserConfig.selectedAccount
            mc = MessagesController.getInstance(account)
            from_id = int(item.get("from_id", 0) or 0)
            avatar_view = BackupImageView(context)
            avatar_view.setRoundRadius(dp(18))
            avatar_drawable = AvatarDrawable()
            peer = mc.getUser(from_id) if from_id > 0 else (mc.getChat(-from_id) if from_id < 0 else None)
            if peer is not None:
                avatar_drawable.setInfo(account, peer)
                avatar_view.setForUserOrChat(peer, avatar_drawable)
            else:
                sname = item.get("sender_name", "") or ""
                avatar_drawable.setInfo(from_id, sname, "")
                avatar_view.setImageDrawable(avatar_drawable)
            outer.addView(avatar_view, LayoutHelper.createLinear(36, 36, Gravity.TOP, 0, 2, 10, 0))
        except Exception:
            pass

        text_col = LinearLayout(context)
        text_col.setOrientation(LinearLayout.VERTICAL)

        top_row = LinearLayout(context)
        top_row.setOrientation(LinearLayout.HORIZONTAL)
        top_row.setGravity(Gravity.CENTER_VERTICAL)

        sender_tv = TextView(context)
        sender_name = item.get("sender_name", self._t("unknown"))
        try:
            Emoji = jclass("org.telegram.messenger.Emoji")
            sender_name = Emoji.replaceEmoji(sender_name, sender_tv.getPaint().getFontMetricsInt(), False)
        except Exception:
            pass
        sender_tv.setText(sender_name)
        sender_tv.setTextColor(pal.primary)
        sender_tv.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13)
        sender_tv.setTypeface(Typeface.DEFAULT_BOLD)
        sender_tv.setSingleLine(True)
        sender_tv.setEllipsize(TextUtils.TruncateAt.END)
        top_row.addView(sender_tv, LayoutHelper.createLinear(0, WRAP_CONTENT, 1.0))

        time_tv = TextView(context)
        time_tv.setText(self._timestamp_text(item.get("timestamp", 0)))
        time_tv.setTextColor(pal.onSurfaceVariant)
        time_tv.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 11)
        top_row.addView(time_tv, LayoutHelper.createLinear(WRAP_CONTENT, WRAP_CONTENT, Gravity.CENTER_VERTICAL, 6, 0, 0, 0))

        text_col.addView(top_row, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT))

        sticker_shown = False
        if cached_mo is not None:
            try:
                is_sticker = bool(cached_mo.isSticker()) or bool(cached_mo.isAnimatedSticker())
                if is_sticker:
                    doc = cached_mo.getDocument()
                    if doc is not None:
                        ImageLocation = jclass("org.telegram.messenger.ImageLocation")
                        FileLoader = jclass("org.telegram.messenger.FileLoader")
                        sticker_view = BackupImageView(context)
                        thumb = FileLoader.getClosestPhotoSizeWithSize(doc.thumbs, 90) if doc.thumbs is not None else None
                        thumb_loc = ImageLocation.getForDocument(thumb, doc) if thumb is not None else None
                        sticker_view.setImage(ImageLocation.getForDocument(doc), "100_100", thumb_loc, "100_100", 0, cached_mo)
                        text_col.addView(sticker_view, LayoutHelper.createLinear(88, 88, 0, 6, 0, 2))
                        sticker_shown = True
                else:
                    thumbs = getattr(cached_mo, "photoThumbs", None)
                    photo_obj = getattr(cached_mo, "photoThumbsObject", None)
                    if thumbs is not None and photo_obj is not None and thumbs.size() > 0:
                        ImageLocation = jclass("org.telegram.messenger.ImageLocation")
                        FileLoader = jclass("org.telegram.messenger.FileLoader")
                        thumb = FileLoader.getClosestPhotoSizeWithSize(thumbs, 120)
                        if thumb is not None:
                            loc = ImageLocation.getForObject(thumb, photo_obj)
                            if loc is not None:
                                media_view = BackupImageView(context)
                                media_view.setRoundRadius(dp(8))
                                media_view.setImage(loc, "100_100", None, cached_mo)
                                text_col.addView(media_view, LayoutHelper.createLinear(72, 72, 0, 6, 0, 2))
            except Exception:
                pass

        text = item.get("text", "")
        if not (sticker_shown and not text):
            msg_tv = TextView(context)
            display_text = None
            if cached_mo is not None:
                try:
                    mt = getattr(cached_mo, "messageText", None)
                    if mt is not None and len(str(mt)) > 0:
                        display_text = mt
                except Exception:
                    pass
            if display_text is None:
                display_text = text if text else self._t("media_placeholder")
                try:
                    Emoji = jclass("org.telegram.messenger.Emoji")
                    display_text = Emoji.replaceEmoji(display_text, msg_tv.getPaint().getFontMetricsInt(), False)
                except Exception:
                    pass
            msg_tv.setText(display_text)
            msg_tv.setTextColor(pal.onSurface)
            msg_tv.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14)
            msg_tv.setMaxLines(3)
            msg_tv.setEllipsize(TextUtils.TruncateAt.END)
            text_col.addView(msg_tv, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT, 0, 4, 0, 0))

        outer.addView(text_col, LayoutHelper.createLinear(0, WRAP_CONTENT, 1.0))

        del_btn = TextView(context)
        del_btn.setText("✕")
        del_btn.setAllCaps(False)
        del_btn.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12.5)
        del_btn.setTextColor(pal.onSurfaceVariant)
        del_btn.setGravity(Gravity.CENTER)
        del_btn.setBackground(_m3_ripple(pal.surfaceContainerHighest, pal.rippleOnSurface, 999, 999))
        del_btn.setClickable(True)
        del_btn.setFocusable(True)

        del_msg_id = item.get("msg_id", 0)
        del_dialog_id = item.get("dialog_id", 0)
        del_is_archive = is_archive

        def on_del(v):
            _m3_haptic(v)
            self._delete_single_notification(
                del_msg_id, del_dialog_id, scroll_ref, dialog_ref, del_is_archive,
                count_badge_ref=count_badge_ref
            )

        del_btn.setOnClickListener(OnClickListener(on_del))
        outer.addView(del_btn, LayoutHelper.createLinear(32, 32, Gravity.CENTER_VERTICAL, 8, 0, 0, 0))

        goto_btn = TextView(context)
        goto_btn.setText("→")
        goto_btn.setAllCaps(False)
        goto_btn.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 16)
        goto_btn.setTypeface(Typeface.DEFAULT_BOLD)
        goto_btn.setTextColor(pal.onPrimaryContainer)
        goto_btn.setGravity(Gravity.CENTER)
        goto_btn.setBackground(_m3_ripple(pal.primaryContainer, pal.rippleOnContainer, 999, 999))
        goto_btn.setClickable(True)
        goto_btn.setFocusable(True)

        did = item.get("dialog_id", 0)
        mid = item.get("msg_id", 0)

        def on_goto(v):
            _m3_haptic(v)
            if dialog_ref[0] is not None:
                dialog_ref[0].dismiss()
            run_on_ui_thread(lambda: _navigate_to_message(did, mid), 200)

        goto_btn.setOnClickListener(OnClickListener(on_goto))
        outer.addView(goto_btn, LayoutHelper.createLinear(36, 36, Gravity.CENTER_VERTICAL, 6, 0, 0, 0))

        return outer

    def _delete_single_notification(self, msg_id, dialog_id, scroll_ref, dialog_ref, is_archive=False, count_badge_ref=None):
        account = UserConfig.selectedAccount
        with _lock:
            if is_archive:
                data = _load_archive(account)
                data = [n for n in data if not (n.get("msg_id") == msg_id and n.get("dialog_id") == dialog_id)]
                _save_archive(account, data)
                if not any(n.get("dialog_id") == dialog_id for n in data):
                    _expanded_archive_dialogs.discard(int(dialog_id))
            else:
                data = _load_notifications(account)
                data = [n for n in data if not (n.get("msg_id") == msg_id and n.get("dialog_id") == dialog_id)]
                _save_notifications(account, data)
                if not any(n.get("dialog_id") == dialog_id for n in data):
                    _expanded_dialogs.discard(int(dialog_id))
        self._refresh_center_content(scroll_ref, dialog_ref, is_archive=is_archive, count_badge_ref=count_badge_ref)
        self._update_all_pills()

    def _delete_dialog_notifications(self, dialog_id, scroll_ref, dialog_ref, is_archive=False, count_badge_ref=None):
        account = UserConfig.selectedAccount
        with _lock:
            if is_archive:
                data = _load_archive(account)
                data = [n for n in data if n.get("dialog_id") != dialog_id]
                _save_archive(account, data)
                _expanded_archive_dialogs.discard(int(dialog_id))
            else:
                data = _load_notifications(account)
                data = [n for n in data if n.get("dialog_id") != dialog_id]
                _save_notifications(account, data)
                _expanded_dialogs.discard(int(dialog_id))
        self._refresh_center_content(scroll_ref, dialog_ref, is_archive=is_archive, count_badge_ref=count_badge_ref)
        self._update_all_pills()

    def _refresh_center_content(self, scroll_ref, dialog_ref, is_archive=False, count_badge_ref=None):
        if scroll_ref[0] is None:
            return
        scroll = scroll_ref[0]
        context = scroll.getContext()
        account = UserConfig.selectedAccount
        with _lock:
            if is_archive:
                data = _load_archive(account)
            else:
                data = _load_notifications(account)
        scroll.removeAllViews()
        content = self._build_notification_view(
            context, data, dialog_ref, scroll_ref, is_archive=is_archive, count_badge_ref=count_badge_ref
        )
        scroll.addView(content)

    def _show_center(self):
        plugin = self

        def do_show():
            fragment = get_last_fragment()
            if not fragment:
                return
            activity = fragment.getParentActivity()
            if not activity:
                return

            account = UserConfig.selectedAccount
            pal = _M3Palette.resolve(activity)
            dp = AndroidUtilities.dp

            auto_archive = plugin.get_setting("auto_archive", True)
            auto_archive_replied = plugin.get_setting("auto_archive_replied", False)
            if auto_archive or auto_archive_replied:
                _run_archiving(account, auto_archive, auto_archive_replied)
            plugin._sync_to_dex()
            try:
                if plugin._bridge is not None and plugin._bridge.loaded:
                    plugin._bridge.call("fetchMissing", jint(account))
            except Exception:
                pass

            with _lock:
                notifs = _load_notifications(account)

            dialog_ref = [None]
            scroll_ref = [None]
            count_badge_ref = [None]
            tab_state = [False]

            builder = AlertDialogBuilder(activity)

            # Root M3 28dp flat tonal dialog surface
            outer_layout = LinearLayout(activity)
            outer_layout.setOrientation(LinearLayout.VERTICAL)
            outer_layout.setBackground(
                _m3_shape(pal.surfaceContainerHigh, 28, 28, _m3_with_alpha(pal.outlineVariant, 0x55))
            )

            # Header bar with title + live count pill
            header_bar = LinearLayout(activity)
            header_bar.setOrientation(LinearLayout.HORIZONTAL)
            header_bar.setGravity(Gravity.CENTER_VERTICAL)
            header_bar.setPadding(dp(20), dp(18), dp(20), dp(10))

            header_title = TextView(activity)
            header_title.setText(plugin._t("notification_center"))
            header_title.setTextColor(pal.onSurface)
            header_title.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 20)
            header_title.setTypeface(Typeface.DEFAULT_BOLD)
            header_title.setSingleLine(True)
            header_title.setEllipsize(TextUtils.TruncateAt.END)
            header_bar.addView(header_title, LayoutHelper.createLinear(0, WRAP_CONTENT, 1.0))

            count_badge = TextView(activity)
            count_badge.setText(str(len(notifs)))
            count_badge.setTextColor(pal.onPrimaryContainer)
            count_badge.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 12.5)
            count_badge.setTypeface(Typeface.DEFAULT_BOLD)
            count_badge.setGravity(Gravity.CENTER)
            count_badge.setPadding(dp(10), dp(4), dp(10), dp(4))
            count_badge.setBackground(_m3_shape(pal.primaryContainer, 999, 999))
            count_badge_ref[0] = count_badge
            header_bar.addView(count_badge, LayoutHelper.createLinear(WRAP_CONTENT, WRAP_CONTENT, Gravity.CENTER_VERTICAL, 8, 0, 0, 0))

            outer_layout.addView(header_bar, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT))

            scroll = ScrollView(activity)
            scroll.setVerticalScrollBarEnabled(False)
            scroll.setClipToPadding(False)
            scroll_ref[0] = scroll
            content = plugin._build_notification_view(
                activity, notifs, dialog_ref, scroll_ref, is_archive=False, count_badge_ref=count_badge_ref
            )
            scroll.addView(content)
            scroll.setMinimumHeight(dp(280))

            if auto_archive:
                tab_bar = LinearLayout(activity)
                tab_bar.setOrientation(LinearLayout.HORIZONTAL)
                tab_bar.setGravity(Gravity.CENTER)
                tab_bar.setPadding(dp(4), dp(4), dp(4), dp(4))
                tab_bar.setBackground(_m3_shape(pal.surfaceContainer, 999, 999))

                tab_notifs = TextView(activity)
                tab_notifs.setText(plugin._t("notifications_tab"))
                tab_notifs.setAllCaps(False)
                tab_notifs.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13.5)
                tab_notifs.setGravity(Gravity.CENTER)
                tab_notifs.setPadding(dp(14), dp(9), dp(14), dp(9))
                tab_notifs.setClickable(True)
                tab_notifs.setFocusable(True)

                tab_archive = TextView(activity)
                tab_archive.setText(plugin._t("archive_tab"))
                tab_archive.setAllCaps(False)
                tab_archive.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 13.5)
                tab_archive.setGravity(Gravity.CENTER)
                tab_archive.setPadding(dp(14), dp(9), dp(14), dp(9))
                tab_archive.setClickable(True)
                tab_archive.setFocusable(True)

                def _apply_tab_style():
                    if not tab_state[0]:
                        tab_notifs.setTextColor(pal.onPrimaryContainer)
                        tab_notifs.setTypeface(Typeface.DEFAULT_BOLD)
                        tab_notifs.setBackground(_m3_ripple(pal.primaryContainer, pal.rippleOnContainer, 999, 999))
                        tab_archive.setTextColor(pal.onSurfaceVariant)
                        tab_archive.setTypeface(Typeface.DEFAULT)
                        tab_archive.setBackground(_m3_ripple(0x00000000, pal.rippleOnSurface, 999, 999))
                    else:
                        tab_archive.setTextColor(pal.onPrimaryContainer)
                        tab_archive.setTypeface(Typeface.DEFAULT_BOLD)
                        tab_archive.setBackground(_m3_ripple(pal.primaryContainer, pal.rippleOnContainer, 999, 999))
                        tab_notifs.setTextColor(pal.onSurfaceVariant)
                        tab_notifs.setTypeface(Typeface.DEFAULT)
                        tab_notifs.setBackground(_m3_ripple(0x00000000, pal.rippleOnSurface, 999, 999))

                _apply_tab_style()

                def on_tab_notifs(v):
                    _m3_haptic(v)
                    if not tab_state[0]:
                        return
                    tab_state[0] = False
                    _apply_tab_style()
                    plugin._refresh_center_content(scroll_ref, dialog_ref, is_archive=False, count_badge_ref=count_badge_ref)

                def on_tab_archive(v):
                    _m3_haptic(v)
                    if tab_state[0]:
                        return
                    tab_state[0] = True
                    _apply_tab_style()
                    plugin._refresh_center_content(scroll_ref, dialog_ref, is_archive=True, count_badge_ref=count_badge_ref)

                tab_notifs.setOnClickListener(OnClickListener(on_tab_notifs))
                tab_archive.setOnClickListener(OnClickListener(on_tab_archive))

                tab_bar.addView(tab_notifs, LayoutHelper.createLinear(0, WRAP_CONTENT, 1.0))
                tab_bar.addView(tab_archive, LayoutHelper.createLinear(0, WRAP_CONTENT, 1.0))

                outer_layout.addView(tab_bar, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT, 16, 2, 16, 8))

            outer_layout.addView(scroll, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT, 1.0))

            def do_clear():
                with _lock:
                    if auto_archive and tab_state[0]:
                        _save_archive(account, [])
                        _expanded_archive_dialogs.clear()
                    else:
                        _save_notifications(account, [])
                        _expanded_dialogs.clear()
                if auto_archive and tab_state[0]:
                    BulletinHelper.show_success(plugin._t("archive_cleared"))
                else:
                    BulletinHelper.show_success(plugin._t("all_cleared"))
                if plugin.get_setting("close_after_clear", False):
                    if dialog_ref[0] is not None:
                        dialog_ref[0].dismiss()
                else:
                    plugin._refresh_center_content(
                        scroll_ref, dialog_ref, is_archive=(auto_archive and tab_state[0]),
                        count_badge_ref=count_badge_ref
                    )
                plugin._update_all_pills()

            def on_clear(v=None):
                if plugin.get_setting("confirm_clear", True):
                    confirm = AlertDialogBuilder(activity)

                    c_card = LinearLayout(activity)
                    c_card.setOrientation(LinearLayout.VERTICAL)
                    c_card.setBackground(
                        _m3_shape(pal.surfaceContainerHigh, 28, 28, _m3_with_alpha(pal.outlineVariant, 0x55))
                    )
                    c_card.setPadding(dp(22), dp(22), dp(22), dp(18))

                    c_title = TextView(activity)
                    c_title.setText(plugin._t("clear_all_title"))
                    c_title.setTextColor(pal.onSurface)
                    c_title.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 19)
                    c_title.setTypeface(Typeface.DEFAULT_BOLD)
                    c_card.addView(c_title, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT, 0, 0, 0, 8))

                    c_msg = TextView(activity)
                    c_msg.setText(plugin._t("clear_all_confirm"))
                    c_msg.setTextColor(pal.onSurfaceVariant)
                    c_msg.setTextSize(TypedValue.COMPLEX_UNIT_DIP, 14.5)
                    c_msg.setLineSpacing(float(dp(2)), 1.0)
                    c_card.addView(c_msg, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT, 0, 0, 0, 20))

                    c_actions = LinearLayout(activity)
                    c_actions.setOrientation(LinearLayout.HORIZONTAL)
                    c_actions.setGravity(Gravity.END | Gravity.CENTER_VERTICAL)

                    cancel_btn = _m3_capsule_button(
                        activity, plugin._t("btn_cancel"),
                        pal.surfaceContainerHighest, pal.onSurface, pal.rippleOnSurface,
                        lambda _v: confirm.dismiss(), pad_h=18, pad_v=10, text_size=14
                    )
                    c_actions.addView(cancel_btn, LayoutHelper.createLinear(WRAP_CONTENT, WRAP_CONTENT, 0, 0, 8, 0))

                    def on_yes(_v):
                        confirm.dismiss()
                        do_clear()

                    del_confirm_btn = _m3_capsule_button(
                        activity, plugin._t("btn_delete"),
                        pal.errorSolid, pal.onErrorSolid, pal.rippleOnError,
                        on_yes, pad_h=20, pad_v=10, text_size=14
                    )
                    c_actions.addView(del_confirm_btn, LayoutHelper.createLinear(WRAP_CONTENT, WRAP_CONTENT))

                    c_card.addView(c_actions, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT))
                    confirm.set_view(c_card)
                    confirm.show()
                    _m3_make_dialog_transparent(confirm)
                else:
                    do_clear()

            # Bottom M3 capsule action bar with edge-to-edge bottom spacing
            nav_pad = min(dp(20), max(0, _m3_nav_bottom() // 3))
            action_bar = LinearLayout(activity)
            action_bar.setOrientation(LinearLayout.HORIZONTAL)
            action_bar.setGravity(Gravity.END | Gravity.CENTER_VERTICAL)
            action_bar.setPadding(dp(16), dp(10), dp(16), dp(16) + nav_pad)

            clear_btn = _m3_capsule_button(
                activity, plugin._t("clear_all"),
                pal.errorBg, pal.errorFg, pal.rippleOnError,
                on_clear, pad_h=18, pad_v=10, text_size=13.5
            )
            action_bar.addView(clear_btn, LayoutHelper.createLinear(WRAP_CONTENT, WRAP_CONTENT, 0, 0, 8, 0))

            close_btn = _m3_capsule_button(
                activity, plugin._t("close"),
                pal.primary, pal.onPrimary, pal.rippleOnPrimary,
                lambda _v: dialog_ref[0].dismiss() if dialog_ref[0] is not None else None,
                pad_h=22, pad_v=10, text_size=13.5
            )
            action_bar.addView(close_btn, LayoutHelper.createLinear(WRAP_CONTENT, WRAP_CONTENT))

            outer_layout.addView(action_bar, LayoutHelper.createLinear(MATCH_PARENT, WRAP_CONTENT))

            builder.set_view(outer_layout)
            builder.create()
            dialog_ref[0] = builder
            builder.show()
            _m3_make_dialog_transparent(builder)

        run_on_ui_thread(do_show, 300)

    def _get_from_id(self, msg):
        from_id_peer = getattr(msg, "from_id", None)
        if from_id_peer is not None:
            uid = getattr(from_id_peer, "user_id", 0)
            if uid:
                return int(uid)
        return 0

    def _get_dialog_id(self, msg):
        peer = getattr(msg, "peer_id", None)
        if peer is None:
            return 0
        user_id = getattr(peer, "user_id", 0)
        chat_id = getattr(peer, "chat_id", 0)
        channel_id = getattr(peer, "channel_id", 0)
        if user_id:
            return int(user_id)
        if chat_id:
            return int(-chat_id)
        if channel_id:
            return int(-channel_id)
        return 0

    def _is_mention(self, msg, current_user_id, mc):
        if getattr(msg, "mentioned", False):
            return True
        entities = getattr(msg, "entities", None)
        if entities is not None:
            for ent in entities:
                ent_class = ent.getClass().getSimpleName()
                if ent_class == "TL_messageEntityMentionName":
                    if getattr(ent, "user_id", 0) == current_user_id:
                        return True
                elif ent_class == "TL_messageEntityMention":
                    text = getattr(msg, "message", "") or ""
                    offset = getattr(ent, "offset", 0)
                    length = getattr(ent, "length", 0)
                    mention_text = text[offset:offset + length].lstrip("@").lower()
                    user = mc.getUser(current_user_id)
                    if user is not None:
                        username = (getattr(user, "username", "") or "").lower()
                        if username and mention_text == username:
                            return True
        return False

    def _is_reply_to_me(self, msg, current_user_id, account):
        reply_to = getattr(msg, "reply_to", None)
        if reply_to is None:
            return False
        reply_to_msg_id = getattr(reply_to, "reply_to_msg_id", 0)
        if not reply_to_msg_id:
            return False
        reply_to_peer_id = getattr(reply_to, "reply_to_peer_id", None)
        if reply_to_peer_id is not None:
            return False
        try:
            reply_from = getattr(reply_to, "reply_from", None)
            if reply_from is not None:
                from_id = getattr(reply_from, "from_id", None)
                if from_id is not None:
                    uid = getattr(from_id, "user_id", 0)
                    if uid == current_user_id:
                        return True
        except:
            pass
        try:
            reply_header = getattr(msg, "replyMessage", None)
            if reply_header is not None:
                reply_msg = getattr(reply_header, "messageOwner", reply_header)
                reply_from_id = self._get_from_id(reply_msg)
                if reply_from_id == current_user_id:
                    return True
        except:
            pass
        dialog_id = self._get_dialog_id(msg)
        try:
            mc = MessagesController.getInstance(account)
            dialog_messages = mc.dialogMessage
            if dialog_messages is not None:
                arr = dialog_messages.get(dialog_id)
                if arr is not None:
                    for i in range(arr.size()):
                        m = arr.get(i)
                        if m is not None and m.getId() == reply_to_msg_id:
                            sender = self._get_from_id(m.messageOwner)
                            return sender == current_user_id
        except:
            pass
        return False

    def _process_message(self, msg, account):
        current_user_id = UserConfig.getInstance(account).getClientUserId()
        from_id = self._get_from_id(msg)

        if from_id == current_user_id:
            return

        dialog_id = self._get_dialog_id(msg)
        if dialog_id == 0:
            return

        if dialog_id > 0:
            return

        mc = MessagesController.getInstance(account)

        is_mention = self._is_mention(msg, current_user_id, mc)
        is_reply = self._is_reply_to_me(msg, current_user_id, account)

        if not is_mention and not is_reply:
            return

        user = mc.getUser(from_id) if from_id > 0 else None
        sender_name = _get_user_name(user, self._t("unknown")) if user is not None else f"{self._t('user_prefix')} {from_id}"

        text = getattr(msg, "message", "") or ""
        msg_id = getattr(msg, "id", 0)

        notif = {
            "msg_id": int(msg_id),
            "dialog_id": int(dialog_id),
            "from_id": int(from_id),
            "sender_name": sender_name,
            "text": text[:500],
            "type": "mention" if is_mention else "reply",
            "timestamp": time.time(),
        }

        with _lock:
            notifs = _load_notifications(account)
            existing_keys = {(int(n.get("dialog_id", 0)), int(n.get("msg_id", 0))) for n in notifs}
            if (int(dialog_id), int(msg_id)) not in existing_keys:
                notifs.insert(0, notif)
                if len(notifs) > 500:
                    notifs = notifs[:500]
                _save_notifications(account, notifs)
                run_on_ui_thread(self._update_nav_badge, 0)
                run_on_ui_thread(self._sync_to_dex, 0)

    def _on_language_change(self, new_index):
        self.set_setting("language", new_index, reload_settings=True)
        if self.get_setting("show_in_drawer", True):
            self._remove_drawer_item()
            self._add_drawer_item()

    def create_settings(self):
        try:
            items = self._inner_create_settings()
        except Exception:
            items = []
        if hasattr(self, '_author_helper'):
            return self._author_helper.append_settings(items)
        return items

    def _inner_create_settings(self):
        settings = [
            Header(text=self._t("header_localization")),
            Selector(
                key="language",
                text=self._t("language"),
                default=0,
                items=["Auto", "English", "Русский"],
                icon="msg_language",
                on_change=self._on_language_change,
            ),
            Divider(),
            Header(text=self._t("header_nc")),
            Text(
                text=self._t("open_nc"),
                icon="msg_notifications",
                on_click=self._on_settings_open_click,
            ),
            Divider(),
            Header(text=self._t("header_button")),
            Switch(
                key="show_in_drawer",
                text=self._t("side_menu"),
                default=True,
                subtext=self._t("side_menu_sub"),
                icon="msg_list",
                on_change=self._on_drawer_toggle,
            ),
            Switch(
                key="show_in_actionbar",
                text=self._t("main_screen"),
                default=False,
                subtext=self._t("main_screen_sub"),
                icon="msg_pin",
                on_change=self._on_actionbar_toggle,
            ),
            Divider(),
            Header(text=self._t("header_navbar")),
            Switch(
                key="show_in_navbar",
                text=self._t("nav_button"),
                default=True,
                subtext=self._t("nav_button_sub"),
                icon="msg_pin",
                on_change=self._on_navbar_toggle,
            ),
            Switch(
                key="confirm_clear",
                text=self._t("confirm_clear"),
                default=True,
                subtext=self._t("confirm_clear_sub"),
                icon="msg_delete",
                on_change=self._on_confirm_clear_change,
            ),
            Divider(),
            Header(text=self._t("header_archiving")),
            Switch(
                key="auto_archive",
                text=self._t("auto_archive"),
                default=True,
                subtext=self._t("auto_archive_sub"),
                icon="msg_archive",
            ),
            Switch(
                key="auto_archive_replied",
                text=self._t("archive_replied"),
                default=False,
                subtext=self._t("archive_replied_sub"),
                icon="msg_forward",
            ),
            Divider(),
            Header(text=self._t("header_clearing")),
            Switch(
                key="close_after_clear",
                text=self._t("close_after_clear"),
                default=False,
                subtext=self._t("close_after_clear_sub"),
                icon="msg_close",
            ),
            Divider(),
        ]

        if self._pill_supported():
            settings.extend([
                Divider(),
                Header(text=self._t("header_pill")),
                Switch(
                    key="pill_enabled",
                    text=self._t("show_pill"),
                    default=False,
                    subtext=self._t("show_pill_sub"),
                    icon="msg_search",
                    on_change=self._on_pill_toggle,
                ),
            ])

        return settings

    def _on_pill_toggle(self, enabled):
        if enabled:
            self._register_nc_pill()
        else:
            self._pill_registered = False
            try:
                active = self._get_active_pills()
                if active is not None:
                    changed = False
                    for i in range(active.size() - 1, -1, -1):
                        if int(active.get(i)) == NC_PILL_ID:
                            active.remove(i)
                            changed = True
                    if changed:
                        self.PillStackConfig.savePillsLayout()
                        run_on_ui_thread(self.PillStackConfig.notifySettingsChanged)
            except:
                pass
            self._active_pills.clear()

# __DEX_BEGIN__
_DEX_PAYLOAD = ""
# __DEX_END__
