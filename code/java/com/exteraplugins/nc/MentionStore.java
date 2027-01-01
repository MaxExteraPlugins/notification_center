package com.exteraplugins.nc;

import org.json.JSONArray;
import org.json.JSONObject;
import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.ChatObject;
import org.telegram.messenger.MessageObject;
import org.telegram.messenger.MessagesController;
import org.telegram.tgnet.ConnectionsManager;
import org.telegram.tgnet.TLObject;
import org.telegram.tgnet.TLRPC;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * In-memory item list fed by the python plugin (which owns data collection).
 * MessageObjects for rendering are cached here; ones missing from the cache
 * are fetched from the server by exact message ids.
 */
public final class MentionStore {

    public static class Item {
        public final long dialogId;
        public final long senderId;
        public final int msgId;
        public final int date;
        public final String senderName;
        public final String text;
        public final boolean mention;

        Item(long dialogId, long senderId, int msgId, int date, String senderName, String text, boolean mention) {
            this.dialogId = dialogId;
            this.senderId = senderId;
            this.msgId = msgId;
            this.date = date;
            this.senderName = senderName;
            this.text = text;
            this.mention = mention;
        }
    }

    public interface Listener {
        void onMentionsChanged();
    }

    /** Implemented by the python side; notified on user-driven changes. */
    public interface DataListener {
        void onItemsChanged();
    }

    private static final Object lock = new Object();
    private static final Map<Integer, List<Item>> itemsByAccount = new HashMap<>();
    private static final int OBJECT_CACHE_MAX = 800;
    private static final Map<String, MessageObject> objectCache = new LinkedHashMap<String, MessageObject>(128, 0.75f, true) {
        @Override
        protected boolean removeEldestEntry(Map.Entry<String, MessageObject> eldest) {
            return size() > OBJECT_CACHE_MAX;
        }
    };
    private static final AtomicBoolean fetchingObjects = new AtomicBoolean(false);
    private static final List<Listener> listeners = new ArrayList<>();
    private static volatile DataListener dataListener;

    private MentionStore() {
    }

    public static void addListener(Listener listener) {
        synchronized (listeners) {
            if (!listeners.contains(listener)) {
                listeners.add(listener);
            }
        }
    }

    public static void removeListener(Listener listener) {
        synchronized (listeners) {
            listeners.remove(listener);
        }
    }

    public static void setDataListener(DataListener listener) {
        dataListener = listener;
    }

    public static int size() {
        return getItems(UserConfigSelectedAccount()).size();
    }

    private static int UserConfigSelectedAccount() {
        return org.telegram.messenger.UserConfig.selectedAccount;
    }

    public static List<Item> getItems(int account) {
        synchronized (lock) {
            List<Item> items = itemsByAccount.get(account);
            return items == null ? new ArrayList<>() : new ArrayList<>(items);
        }
    }

    /** Replaces the whole item list with the plugin's notifications. */
    public static void syncFromJson(int account, String json) {
        List<Item> parsed = new ArrayList<>();
        try {
            JSONArray arr = new JSONArray(json);
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.optJSONObject(i);
                if (o == null) {
                    continue;
                }
                parsed.add(new Item(
                        o.optLong("dialog_id", 0),
                        o.optLong("sender_id", 0),
                        o.optInt("msg_id", 0),
                        o.optInt("date", 0),
                        o.optString("sender_name", ""),
                        o.optString("text", ""),
                        o.optBoolean("mention", false)));
            }
        } catch (Throwable t) {
            Main.log("syncFromJson parse failed", t);
            return;
        }
        parsed.sort((a, b) -> Integer.compare(b.date, a.date));
        synchronized (lock) {
            itemsByAccount.put(account, parsed);
        }
        notifyChanged();
    }

    public static String getItemsJson(int account) {
        JSONArray arr = new JSONArray();
        synchronized (lock) {
            List<Item> items = itemsByAccount.get(account);
            if (items != null) {
                for (Item item : items) {
                    try {
                        JSONObject o = new JSONObject();
                        o.put("dialog_id", item.dialogId);
                        o.put("sender_id", item.senderId);
                        o.put("msg_id", item.msgId);
                        o.put("date", item.date);
                        o.put("sender_name", item.senderName == null ? "" : item.senderName);
                        o.put("text", item.text == null ? "" : item.text);
                        o.put("mention", item.mention);
                        arr.put(o);
                    } catch (Throwable ignored) {
                    }
                }
            }
        }
        return arr.toString();
    }

    public static void hide(int account, long dialogId, int msgId) {
        removeInternal(account, dialogId, msgId);
    }

    public static void clearAll(int account) {
        synchronized (lock) {
            itemsByAccount.put(account, new ArrayList<>());
        }
        notifyChanged();
        notifyDataChanged();
    }

    private static void removeInternal(int account, long dialogId, int msgId) {
        boolean changed = false;
        synchronized (lock) {
            List<Item> items = itemsByAccount.get(account);
            if (items != null) {
                for (int i = 0; i < items.size(); i++) {
                    Item item = items.get(i);
                    if (item.msgId == msgId && item.dialogId == dialogId) {
                        items.remove(i);
                        changed = true;
                        break;
                    }
                }
            }
        }
        synchronized (objectCache) {
            objectCache.remove(account + ":" + dialogId + ":" + msgId);
        }
        if (changed) {
            notifyChanged();
            notifyDataChanged();
        }
    }

    // ---- message object cache ----

    public static MessageObject getObject(int account, long dialogId, int msgId) {
        synchronized (objectCache) {
            return objectCache.get(account + ":" + dialogId + ":" + msgId);
        }
    }

    private static void putObject(int account, long dialogId, int msgId, MessageObject mo) {
        synchronized (objectCache) {
            objectCache.put(account + ":" + dialogId + ":" + msgId, mo);
        }
    }

    /**
     * Cached real MessageObject, or a minimal text-only one built from the
     * item fields (used until the real message is fetched). The synthetic
     * object is not cached, so the real one still gets fetched (bringing
     * media previews along).
     */
    static Object getChatCompat(MessagesController mc, long id) {
        if (mc == null) return null;
        try {
            java.lang.reflect.Method m = MessagesController.class.getMethod("getChat", Long.class);
            return m.invoke(mc, Long.valueOf(id));
        } catch (Throwable ignored) {}
        return null;
    }

    static Object getUserCompat(MessagesController mc, long id) {
        if (mc == null) return null;
        try {
            java.lang.reflect.Method m = MessagesController.class.getMethod("getUser", Long.class);
            return m.invoke(mc, Long.valueOf(id));
        } catch (Throwable ignored) {}
        return null;
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static void addGetMsgIds(Object req, List<Integer> ids) {
        if (req == null || ids == null) return;
        Object idList = getF(req, "id");
        if (!(idList instanceof List)) return;
        List list = (List) idList;
        boolean useInputMsg = req.getClass().getName().startsWith("org.telegram.tlgen.");
        for (Integer mid : ids) {
            if (mid == null) continue;
            if (useInputMsg) {
                Object im = newTl("org.telegram.tlgen.TLGen_InputMessage_inputMessageID", "org.telegram.tgnet.TLRPC$TL_inputMessageID");
                if (im != null) {
                    setF(im, "id", mid);
                    list.add(im);
                    continue;
                }
            }
            list.add(mid);
        }
    }

    public static MessageObject getObjectOrSynthetic(int account, Item item) {
        MessageObject cached = getObject(account, item.dialogId, item.msgId);
        if (cached != null) {
            return cached;
        }
        try {
            Object msg = newTl("org.telegram.tgnet.TLRPC$TL_message", "org.telegram.tlgen.TLGen_Message_message");
            if (msg == null) return null;
            setF(msg, "id", item.msgId);
            setF(msg, "date", item.date);
            setF(msg, "message", item.text == null ? "" : item.text);
            if (item.dialogId > 0) {
                Object peer = newTl("org.telegram.tlgen.TLGen_Peer_peerUser", "org.telegram.tgnet.TLRPC$TL_peerUser");
                if (peer != null) setF(peer, "user_id", item.dialogId);
                setF(msg, "peer_id", peer);
            } else {
                Object chat = getChatCompat(MessagesController.getInstance(account), -item.dialogId);
                if (isChannelCompat(chat)) {
                    Object peer = newTl("org.telegram.tlgen.TLGen_Peer_peerChannel", "org.telegram.tgnet.TLRPC$TL_peerChannel");
                    if (peer != null) setF(peer, "channel_id", -item.dialogId);
                    setF(msg, "peer_id", peer);
                } else {
                    Object peer = newTl("org.telegram.tlgen.TLGen_Peer_peerChat", "org.telegram.tgnet.TLRPC$TL_peerChat");
                    if (peer != null) setF(peer, "chat_id", -item.dialogId);
                    setF(msg, "peer_id", peer);
                }
            }
            if (item.senderId > 0) {
                Object fromPeer = newTl("org.telegram.tlgen.TLGen_Peer_peerUser", "org.telegram.tgnet.TLRPC$TL_peerUser");
                if (fromPeer != null) setF(fromPeer, "user_id", item.senderId);
                setF(msg, "from_id", fromPeer);
            }
            return newMo(account, msg, false, false);
        } catch (Throwable t) {
            Main.log("getObjectOrSynthetic failed", t);
            return null;
        }
    }

    /**
     * Items restored from a sync before their MessageObject was cached:
     * fetch exactly those messages by id (senders arrive with them, fixing
     * names and avatars).
     */
    public static void fetchMissingObjects(int account) {
        if (!fetchingObjects.compareAndSet(false, true)) {
            return;
        }
        try {
            Map<Long, List<Integer>> missing = new HashMap<>();
            List<Item> snapshot;
            synchronized (lock) {
                snapshot = new ArrayList<>(getItems(account));
            }
            for (Item item : snapshot) {
                if (getObject(account, item.dialogId, item.msgId) == null) {
                    List<Integer> ids = missing.computeIfAbsent(item.dialogId, k -> new ArrayList<>());
                    if (!ids.contains(item.msgId)) {
                        ids.add(item.msgId);
                    }
                }
            }
            if (missing.isEmpty()) {
                fetchingObjects.set(false);
                return;
            }
            Map<Long, List<Integer>> trimmed = new HashMap<>();
            for (Map.Entry<Long, List<Integer>> entry : missing.entrySet()) {
                if (trimmed.size() >= 20) {
                    break;
                }
                trimmed.put(entry.getKey(), entry.getValue());
            }
            missing = trimmed;
            MessagesController mc = MessagesController.getInstance(account);
            java.util.concurrent.atomic.AtomicInteger remaining =
                    new java.util.concurrent.atomic.AtomicInteger(missing.size());
            for (Map.Entry<Long, List<Integer>> entry : missing.entrySet()) {
                long dialogId = entry.getKey();
                List<Integer> wantedIds = entry.getValue();
                Object request = buildGetMessagesReq(mc, dialogId, wantedIds);
                if (request == null) {
                    if (remaining.decrementAndGet() == 0) {
                        fetchingObjects.set(false);
                    }
                    continue;
                }
                sendReq(account, request, (response, error) -> {
                    try {
                        if (isMessagesResp(response)) {
                            cacheOnlyResponse(account, dialogId, wantedIds, response);
                        }
                    } catch (Throwable t) {
                        Main.log("cacheOnlyResponse failed", t);
                    }
                    if (remaining.decrementAndGet() == 0) {
                        fetchingObjects.set(false);
                    }
                });
            }
        } catch (Throwable t) {
            fetchingObjects.set(false);
            Main.log("fetchMissingObjects failed", t);
        }
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static void cacheOnlyResponse(int account, long dialogId, List<Integer> wantedIds, Object res) {
        List messages = asList(getF(res, "messages"));
        if (messages == null || messages.isEmpty()) {
            return;
        }
        MessagesController mc = MessagesController.getInstance(account);
        List usersList = asList(getF(res, "users"));
        List chatsList = asList(getF(res, "chats"));
        try {
            if (usersList != null) invokeTwo(mc, "putUsers", usersList, Boolean.TRUE);
            if (chatsList != null) invokeTwo(mc, "putChats", chatsList, Boolean.TRUE);
        } catch (Throwable ignored) {
        }
        HashMap users = new HashMap();
        if (usersList != null) {
            for (Object u : usersList) {
                if (u != null) users.put(getLong(u, "id"), u);
            }
        }
        HashMap chats = new HashMap();
        if (chatsList != null) {
            for (Object c : chatsList) {
                if (c != null) chats.put(getLong(c, "id"), c);
            }
        }
        boolean changed = false;
        List<MessageObject> loaded = new ArrayList<>();
        for (Object msg : messages) {
            int mid = getInt(msg, "id");
            if (msg == null || !wantedIds.contains(mid)) {
                continue;
            }
            try {
                MessageObject mo = newMoFull(account, msg, users, chats, true, true);
                if (mo != null) {
                    putObject(account, dialogId, mid, mo);
                    loaded.add(mo);
                    changed = true;
                }
            } catch (Throwable ignored) {
            }
        }
        if (changed) {
            notifyChanged();
            fetchMissingReplies(account, loaded);
        }
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static void fetchMissingReplies(int account, List<MessageObject> parents) {
        if (parents == null || parents.isEmpty()) {
            return;
        }
        try {
            Map<Long, List<Integer>> neededByDialog = new HashMap<>();
            Map<String, List<MessageObject>> waiters = new HashMap<>();
            boolean attachedFromCache = false;
            for (MessageObject mo : parents) {
                Object owner = getF(mo, "messageOwner");
                Object replyTo = getF(owner, "reply_to");
                if (owner == null || replyTo == null) {
                    continue;
                }
                int replyMsgId = getInt(replyTo, "reply_to_msg_id");
                if (replyMsgId == 0 || mo.hasValidReplyMessageObject()) {
                    continue;
                }
                long replyDialogId = mo.getDialogId();
                Object replyPeer = getF(replyTo, "reply_to_peer_id");
                if (replyPeer != null) {
                    long rpid = getPeerIdCompat(replyPeer);
                    if (rpid != 0) {
                        replyDialogId = rpid;
                    }
                }
                MessageObject cachedReply = getObject(account, replyDialogId, replyMsgId);
                Object cachedOwner = getF(cachedReply, "messageOwner");
                if (cachedReply != null && cachedOwner != null) {
                    setF(owner, "replyMessage", cachedOwner);
                    mo.replyMessageObject = cachedReply;
                    attachedFromCache = true;
                    continue;
                }
                String key = replyDialogId + ":" + replyMsgId;
                List<MessageObject> list = waiters.computeIfAbsent(key, k -> new ArrayList<>());
                list.add(mo);
                List<Integer> ids = neededByDialog.computeIfAbsent(replyDialogId, k -> new ArrayList<>());
                if (!ids.contains(replyMsgId)) {
                    ids.add(replyMsgId);
                }
            }
            if (attachedFromCache) {
                notifyChanged();
            }
            if (neededByDialog.isEmpty()) {
                return;
            }
            MessagesController mc = MessagesController.getInstance(account);
            for (Map.Entry<Long, List<Integer>> entry : neededByDialog.entrySet()) {
                long replyDialogId = entry.getKey();
                List<Integer> replyIds = entry.getValue();
                Object request = buildGetMessagesReq(mc, replyDialogId, replyIds);
                if (request == null) {
                    continue;
                }
                sendReq(account, request, (response, error) -> {
                    try {
                        if (!isMessagesResp(response)) {
                            return;
                        }
                        List messages = asList(getF(response, "messages"));
                        if (messages == null || messages.isEmpty()) {
                            return;
                        }
                        List usersList = asList(getF(response, "users"));
                        List chatsList = asList(getF(response, "chats"));
                        try {
                            if (usersList != null) invokeTwo(mc, "putUsers", usersList, Boolean.TRUE);
                            if (chatsList != null) invokeTwo(mc, "putChats", chatsList, Boolean.TRUE);
                        } catch (Throwable ignored) {
                        }
                        HashMap users = new HashMap();
                        if (usersList != null) {
                            for (Object u : usersList) {
                                if (u != null) users.put(getLong(u, "id"), u);
                            }
                        }
                        HashMap chats = new HashMap();
                        if (chatsList != null) {
                            for (Object c : chatsList) {
                                if (c != null) chats.put(getLong(c, "id"), c);
                            }
                        }
                        boolean updated = false;
                        for (Object replyMsg : messages) {
                            if (replyMsg == null) {
                                continue;
                            }
                            int rmid = getInt(replyMsg, "id");
                            String key = replyDialogId + ":" + rmid;
                            List<MessageObject> waitingParents = waiters.get(key);
                            if (waitingParents == null || waitingParents.isEmpty()) {
                                continue;
                            }
                            try {
                                MessageObject replyMo = newMoFull(account, replyMsg, users, chats, true, true);
                                if (replyMo == null) continue;
                                putObject(account, replyDialogId, rmid, replyMo);
                                for (MessageObject parent : waitingParents) {
                                    Object po = getF(parent, "messageOwner");
                                    if (po != null) {
                                        setF(po, "replyMessage", replyMsg);
                                    }
                                    parent.replyMessageObject = replyMo;
                                    updated = true;
                                }
                            } catch (Throwable ignored) {
                            }
                        }
                        if (updated) {
                            notifyChanged();
                        }
                    } catch (Throwable t) {
                        Main.log("fetchMissingReplies callback failed", t);
                    }
                });
            }
        } catch (Throwable t) {
            Main.log("fetchMissingReplies failed", t);
        }
    }

    // ---- notifications ----

    private static void notifyChanged() {
        AndroidUtilities.runOnUIThread(() -> {
            List<Listener> copy;
            synchronized (listeners) {
                copy = new ArrayList<>(listeners);
            }
            for (Listener l : copy) {
                try {
                    l.onMentionsChanged();
                } catch (Throwable ignored) {
                }
            }
        });
    }

    private static void notifyDataChanged() {
        DataListener listener = dataListener;
        if (listener == null) {
            return;
        }
        AndroidUtilities.runOnUIThread(() -> {
            try {
                listener.onItemsChanged();
            } catch (Throwable ignored) {
            }
        });
    }

    static void log(String message, Throwable t) {
        Main.log(message, t);
    }

    private static Object newTl(String primary, String fallback) {
        for (String n : new String[]{primary, fallback}) {
            try { return Class.forName(n).getDeclaredConstructor().newInstance(); } catch (Throwable ignored) {}
        }
        return null;
    }

    private static Object getF(Object o, String name) {
        if (o == null) return null;
        Class<?> c = o.getClass();
        while (c != null && c != Object.class) {
            try { java.lang.reflect.Field f = c.getDeclaredField(name); f.setAccessible(true); return f.get(o); }
            catch (NoSuchFieldException ignored) { c = c.getSuperclass(); }
            catch (Throwable ignored) { return null; }
        }
        return null;
    }

    private static void setF(Object o, String name, Object v) {
        if (o == null) return;
        Class<?> c = o.getClass();
        while (c != null && c != Object.class) {
            try { java.lang.reflect.Field f = c.getDeclaredField(name); f.setAccessible(true); f.set(o, v); return; }
            catch (NoSuchFieldException ignored) { c = c.getSuperclass(); }
            catch (Throwable ignored) { return; }
        }
    }

    private static int getInt(Object o, String name) {
        Object v = getF(o, name);
        return v instanceof Number ? ((Number) v).intValue() : 0;
    }

    private static long getLong(Object o, String name) {
        Object v = getF(o, name);
        return v instanceof Number ? ((Number) v).longValue() : 0L;
    }

    private static List<?> asList(Object o) {
        return o instanceof List ? (List<?>) o : null;
    }

    private static boolean isMessagesResp(Object o) {
        return o != null && (o.getClass().getName().contains("messages_Messages") || getF(o, "messages") instanceof List);
    }

    private static boolean isChannelCompat(Object chat) {
        if (chat == null) return false;
        try {
            for (java.lang.reflect.Method m : ChatObject.class.getMethods()) {
                if ("isChannel".equals(m.getName()) && m.getParameterTypes().length == 1
                        && java.lang.reflect.Modifier.isStatic(m.getModifiers())
                        && m.getParameterTypes()[0].isInstance(chat)) {
                    return Boolean.TRUE.equals(m.invoke(null, chat));
                }
            }
        } catch (Throwable ignored) {}
        return false;
    }

    private static Object getInputChannelCompat(MessagesController mc, Object chat) {
        if (mc == null || chat == null) return null;
        try {
            for (java.lang.reflect.Method m : mc.getClass().getMethods()) {
                if ("getInputChannel".equals(m.getName()) && m.getParameterTypes().length == 1
                        && m.getParameterTypes()[0].isInstance(chat)) {
                    return m.invoke(mc, chat);
                }
            }
        } catch (Throwable ignored) {}
        return null;
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static Object buildGetMessagesReq(MessagesController mc, long dialogId, List<Integer> ids) {
        if (dialogId < 0) {
            Object chat = getChatCompat(mc, -dialogId);
            if (isChannelCompat(chat)) {
                Object inputChannel = getInputChannelCompat(mc, chat);
                if (inputChannel == null) return null;
                Object req = newTl("org.telegram.tlgen.TLMethod_channels_getMessages", "org.telegram.tgnet.TLRPC$TL_channels_getMessages");
                if (req == null) return null;
                setF(req, "channel", inputChannel);
                addGetMsgIds(req, ids);
                return req;
            }
        }
        Object req = newTl("org.telegram.tlgen.TLMethod_messages_getMessages", "org.telegram.tgnet.TLRPC$TL_messages_getMessages");
        if (req == null) return null;
        addGetMsgIds(req, ids);
        return req;
    }

    private interface RespCb {
        void onDone(Object response, Object error);
    }

    private static void sendReq(int account, Object req, final RespCb cb) {
        try {
            ConnectionsManager cm = ConnectionsManager.getInstance(account);
            Class<?> rdCls = Class.forName("org.telegram.tgnet.RequestDelegate");
            Object proxy = java.lang.reflect.Proxy.newProxyInstance(
                    rdCls.getClassLoader(),
                    new Class<?>[]{rdCls},
                    (p, method, args) -> {
                        if ("run".equals(method.getName()) && args != null && args.length == 2) {
                            cb.onDone(args[0], args[1]);
                        }
                        return null;
                    }
            );
            for (java.lang.reflect.Method m : cm.getClass().getMethods()) {
                if ("sendRequest".equals(m.getName()) && m.getParameterTypes().length == 2
                        && m.getParameterTypes()[1] == rdCls) {
                    m.invoke(cm, req, proxy);
                    return;
                }
            }
        } catch (Throwable t) {
            Main.log("sendReq failed", t);
        }
    }

    private static void invokeTwo(Object target, String name, Object a, Object b) {
        if (target == null) return;
        try {
            for (java.lang.reflect.Method m : target.getClass().getMethods()) {
                if (name.equals(m.getName()) && m.getParameterTypes().length == 2
                        && m.getParameterTypes()[0].isInstance(a)
                        && (m.getParameterTypes()[1] == boolean.class || m.getParameterTypes()[1] == Boolean.class)) {
                    m.invoke(target, a, b);
                    return;
                }
            }
        } catch (Throwable ignored) {}
    }

    private static long getPeerIdCompat(Object peer) {
        if (peer == null) return 0L;
        try {
            for (java.lang.reflect.Method m : MessageObject.class.getMethods()) {
                if ("getPeerId".equals(m.getName()) && m.getParameterTypes().length == 1
                        && java.lang.reflect.Modifier.isStatic(m.getModifiers())
                        && m.getParameterTypes()[0].isInstance(peer)) {
                    Object r = m.invoke(null, peer);
                    if (r instanceof Number) return ((Number) r).longValue();
                }
            }
        } catch (Throwable ignored) {}
        return 0L;
    }

    private static MessageObject newMo(int account, Object msg, boolean gen, boolean check) {
        if (msg == null) return null;
        try {
            for (java.lang.reflect.Constructor<?> c : MessageObject.class.getConstructors()) {
                Class<?>[] pt = c.getParameterTypes();
                if (pt.length == 4 && pt[0] == int.class && pt[1].isInstance(msg)
                        && pt[2] == boolean.class && pt[3] == boolean.class) {
                    return (MessageObject) c.newInstance(account, msg, gen, check);
                }
            }
        } catch (Throwable ignored) {}
        return null;
    }

    private static MessageObject newMoFull(int account, Object msg, Object users, Object chats, boolean gen, boolean check) {
        if (msg == null) return null;
        try {
            for (java.lang.reflect.Constructor<?> c : MessageObject.class.getConstructors()) {
                Class<?>[] pt = c.getParameterTypes();
                if (pt.length == 6 && pt[0] == int.class && pt[1].isInstance(msg)
                        && pt[2].isInstance(users) && pt[3].isInstance(chats)
                        && pt[4] == boolean.class && pt[5] == boolean.class) {
                    return (MessageObject) c.newInstance(account, msg, users, chats, gen, check);
                }
            }
        } catch (Throwable ignored) {}
        return newMo(account, msg, gen, check);
    }
}
