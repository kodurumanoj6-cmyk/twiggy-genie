import React, { useEffect, useRef, useState } from 'react';
import {
  Sparkles,
  Send,
  ShoppingCart,
  PackageCheck,
  Users,
  Settings,
  LogOut,
  Mic,
  MicOff,
  Volume2,
  VolumeX,
  Wrench,
  ChevronDown,
  ChevronRight,
  Trash2,
  Plus,
  Minus,
  ShieldAlert,
  CheckCircle2,
  MapPin,
  Clock,
  RotateCcw,
} from 'lucide-react';
import { apiFetch, getStoredToken, setStoredToken, streamChat } from './api';
import AuthScreen from './components/AuthScreen';
import ProfileModal from './components/ProfileModal';
import OrderTracker from './components/OrderTracker';
import GroupOrderPanel from './components/GroupOrderPanel';

function ToolTrace({ trace }) {
  const [open, setOpen] = useState(false);
  if (!trace || trace.length === 0) return null;

  return (
    <div className="mt-2 rounded-xl border border-stone-200 bg-stone-50 overflow-hidden text-xs">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between px-3 py-1.5 text-stone-600 hover:bg-stone-100 font-medium"
      >
        <span className="inline-flex items-center gap-1.5">
          <Wrench className="w-3.5 h-3.5 text-orange-500" />
          MCP Tool Trace ({trace.length} call{trace.length > 1 ? 's' : ''})
        </span>
        {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
      </button>
      {open && (
        <div className="border-t border-stone-200 p-2.5 space-y-2 max-h-60 overflow-auto">
          {trace.map((step, i) => (
            <div key={i} className="bg-white rounded-lg border border-stone-200 p-2">
              <div className="flex items-center justify-between mb-1">
                <span className="font-mono font-semibold text-orange-700">{step.tool}</span>
                <span className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${step.success ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700'}`}>
                  {step.success ? 'OK' : 'BLOCKED'}
                </span>
              </div>
              <div className="text-[11px] text-stone-500 font-mono break-all">
                args: {JSON.stringify(step.arguments)}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function FormattedText({ text }) {
  // Safe inline markdown rendering (bold + inline code + newlines) without dangerouslySetInnerHTML
  return (
    <div className="whitespace-pre-wrap leading-relaxed text-sm">
      {text.split('\n').map((line, li) => (
        <p key={li} className={li > 0 ? 'mt-1' : ''}>
          {line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, pi) => {
            if (part.startsWith('**') && part.endsWith('**')) {
              return <strong key={pi}>{part.slice(2, -2)}</strong>;
            }
            if (part.startsWith('`') && part.endsWith('`')) {
              return (
                <code key={pi} className="px-1 py-0.5 rounded bg-stone-200/70 font-mono text-xs text-stone-800">
                  {part.slice(1, -1)}
                </code>
              );
            }
            return <span key={pi}>{part}</span>;
          })}
        </p>
      ))}
    </div>
  );
}

export default function App() {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(true);
  const [showProfile, setShowProfile] = useState(false);

  const initialGroupCode = new URLSearchParams(window.location.search).get('group') || '';
  const [rightTab, setRightTab] = useState(initialGroupCode ? 'group' : 'cart');

  const [conversationId, setConversationId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);

  const [cart, setCart] = useState({ items: [], item_count: 0, total: 0, subtotal: 0 });
  const [preview, setPreview] = useState(null);
  const [hvChecked, setHvChecked] = useState(false);
  const [orders, setOrders] = useState([]);
  const [suggestions, setSuggestions] = useState(null);
  const [usuals, setUsuals] = useState([]);
  const [actionError, setActionError] = useState('');

  // Voice input/output (Bonus)
  const [voiceOut, setVoiceOut] = useState(false);
  const [listening, setListening] = useState(false);
  const [voiceLang, setVoiceLang] = useState('en-IN');
  const [voiceStatus, setVoiceStatus] = useState('');
  const recognitionRef = useRef(null);
  const voiceTranscriptRef = useRef('');
  const chatEndRef = useRef(null);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, streaming]);

  // Bootstrap session from stored token
  useEffect(() => {
    const tok = getStoredToken();
    if (!tok) {
      setBooting(false);
      return;
    }
    apiFetch('/api/profile')
      .then((u) => setUser(u))
      .catch(() => setStoredToken(''))
      .finally(() => setBooting(false));
  }, []);

  const refreshData = async () => {
    if (!user) return;
    try {
      const [cartData, orderData, sugData, usualData] = await Promise.all([
        apiFetch('/api/cart'),
        apiFetch('/api/orders'),
        apiFetch('/api/suggestions/time'),
        apiFetch('/api/profile/usuals'),
      ]);
      setCart(cartData);
      setOrders(orderData.orders || []);
      setSuggestions(sugData);
      setUsuals(usualData.usuals || []);
    } catch {
      // ignore transient errors
    }
  };

  useEffect(() => {
    if (!user) return;
    refreshData();
    setMessages((prev) =>
      prev.length > 0
        ? prev
        : [
            {
              id: 'welcome',
              role: 'assistant',
              content:
                `Hey ${user.name}! I'm **Twiggy Genie**.\n` +
                `Your profile guardrails are active: **${user.diet.toUpperCase()}**` +
                (user.allergens?.length ? ` · avoiding **${user.allergens.join(', ')}**` : '') +
                ` · **${user.city}**.\n\n` +
                `Try: *"Order something spicy under ₹300 that arrives in 30 minutes"* or Hinglish: *"kuch spicy veg bhej under 400"*.`,
              tool_trace: [],
            },
          ]
    );
  }, [user?.id, user?.diet, user?.city, JSON.stringify(user?.allergens)]);

  // Live order status updates pushed into chat & tracker via SSE (G3)
  useEffect(() => {
    if (!user) return;
    const tok = getStoredToken();
    if (!tok) return;
    const es = new EventSource(`/api/orders/events?token=${encodeURIComponent(tok)}`);
    es.addEventListener('order_status', (evt) => {
      try {
        const data = JSON.parse(evt.data);
        setOrders((prev) => {
          const exists = prev.some((o) => o.order_id === data.order_id);
          if (!exists) return prev;
          return prev.map((o) =>
            o.order_id === data.order_id
              ? { ...o, status: data.status, status_history: data.status_history, updated_at: data.updated_at }
              : o
          );
        });
        setMessages((prev) => [
          ...prev,
          {
            id: `sse-${Date.now()}-${Math.random()}`,
            role: 'system',
            content: `Live update · Order **${data.order_id}** (${data.restaurant_name}) is now **${data.status}**.`,
          },
        ]);
      } catch {
        // ignore parse error
      }
    });
    return () => es.close();
  }, [user?.id]);

  const speak = (text) => {
    if (!voiceOut || !('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();
    const clean = text.replace(/[*`_#]/g, '').replace(/[^\x00-\x7F₹]/g, ' ').replace(/\s+/g, ' ').trim();
    const utter = new SpeechSynthesisUtterance(clean.slice(0, 350));
    utter.lang = voiceLang;
    window.speechSynthesis.speak(utter);
  };

  const toggleVoiceInput = async () => {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      setVoiceStatus('');
      setActionError('Voice input requires Chrome or Edge (Web Speech API not supported in this browser).');
      return;
    }
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }

    setActionError('');
    setVoiceStatus('Requesting microphone access...');

    // Explicitly request mic permission first so silent permission blocks surface immediately
    if (navigator.mediaDevices?.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        stream.getTracks().forEach((t) => t.stop());
      } catch (permErr) {
        setVoiceStatus('');
        if (permErr?.name === 'NotAllowedError' || permErr?.name === 'PermissionDeniedError') {
          setActionError('Microphone permission blocked. Click the lock/tune icon in your browser address bar, allow Microphone, and try again.');
        } else if (permErr?.name === 'NotFoundError') {
          setActionError('No microphone detected on this device. Check your audio input settings.');
        } else {
          setActionError(`Microphone error: ${permErr?.message || 'Unable to access microphone.'}`);
        }
        return;
      }
    }

    const rec = new SpeechRec();
    rec.lang = voiceLang;
    rec.interimResults = true; // show live words as the user speaks
    rec.continuous = false;
    rec.maxAlternatives = 1;
    voiceTranscriptRef.current = '';

    rec.onstart = () => {
      setListening(true);
      setVoiceStatus(`Listening (${voiceLang})... speak now`);
    };

    rec.onresult = (e) => {
      let interim = '';
      let finalTxt = '';
      for (let i = 0; i < e.results.length; i++) {
        const chunk = e.results[i][0]?.transcript || '';
        if (e.results[i].isFinal) finalTxt += chunk + ' ';
        else interim += chunk;
      }
      const combined = (finalTxt + interim).trim();
      if (combined) {
        voiceTranscriptRef.current = combined;
        setInput(combined);
        setVoiceStatus(`Heard: "${combined}"`);
      }
    };

    rec.onerror = (e) => {
      setListening(false);
      const code = e?.error || 'unknown';
      const msgs = {
        'no-speech': 'No speech detected. Please speak louder or closer to the mic and try again.',
        'not-allowed': 'Microphone permission denied. Allow mic access in your browser settings.',
        'audio-capture': 'No microphone found. Check that your mic is plugged in and selected.',
        'network': 'Speech recognition network error. Chrome requires internet access for voice recognition.',
        'aborted': '',
      };
      setVoiceStatus('');
      if (msgs[code] !== undefined) {
        if (msgs[code]) setActionError(msgs[code]);
      } else {
        setActionError(`Voice recognition error (${code}). Try again or switch language.`);
      }
    };

    rec.onend = () => {
      setListening(false);
      const heard = voiceTranscriptRef.current.trim();
      if (heard) {
        setVoiceStatus(`Ready to send: "${heard}" — press Send or tap mic to re-record.`);
      } else {
        setVoiceStatus('');
      }
    };

    recognitionRef.current = rec;
    try {
      rec.start();
    } catch (startErr) {
      setListening(false);
      setVoiceStatus('');
      setActionError(`Could not start voice input: ${startErr?.message || 'Try again.'}`);
    }
  };

  const sendMessage = async (textOverride = null) => {
    const msg = (textOverride ?? input).trim();
    if (!msg || streaming) return;
    setActionError('');
    setInput('');

    const userMsg = { id: `u-${Date.now()}`, role: 'user', content: msg };
    const assistantId = `a-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      userMsg,
      { id: assistantId, role: 'assistant', content: '', tool_trace: [], streaming: true },
    ]);
    setStreaming(true);

    try {
      await streamChat({ message: msg, conversationId, highValueConfirmed: hvChecked }, (event, payload) => {
        if (event === 'tool') {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, tool_trace: [...(m.tool_trace || []), payload] } : m
            )
          );
        } else if (event === 'token') {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, content: (m.content || '') + payload.text } : m
            )
          );
        } else if (event === 'done') {
          setConversationId(payload.conversation_id);
          setCart(payload.cart);
          if (payload.preview) {
            setPreview(payload.preview);
            setHvChecked(false);
            setRightTab('cart');
          }
          if (payload.order) {
            setPreview(null);
            setOrders((prev) => [payload.order, ...prev.filter((o) => o.order_id !== payload.order.order_id)]);
            setRightTab('orders');
          }
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    content: payload.reply,
                    tool_trace: payload.tool_trace,
                    meta: payload.meta,
                    streaming: false,
                  }
                : m
            )
          );
          speak(payload.reply);
        }
      });
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId ? { ...m, content: `Error: ${err.message}`, streaming: false } : m
        )
      );
    } finally {
      setStreaming(false);
    }
  };

  const handleQtyChange = async (dishId, nextQty) => {
    setActionError('');
    try {
      const updated = await apiFetch(`/api/cart/items/${dishId}`, {
        method: 'PUT',
        body: JSON.stringify({ quantity: nextQty }),
      });
      setCart(updated);
      setPreview(null);
    } catch (err) {
      setActionError(err.message);
    }
  };

  const handlePreviewOrder = async () => {
    setActionError('');
    try {
      const pv = await apiFetch('/api/orders/preview', {
        method: 'POST',
        body: JSON.stringify({ high_value_confirmed: hvChecked }),
      });
      setPreview(pv);
    } catch (err) {
      setActionError(err.message);
    }
  };

  const handleConfirmOrder = async () => {
    if (!preview?.confirmation_id) return;
    setActionError('');
    try {
      const order = await apiFetch('/api/orders/place', {
        method: 'POST',
        body: JSON.stringify({
          confirmation_id: preview.confirmation_id,
          high_value_confirmed: hvChecked,
        }),
      });
      setPreview(null);
      setHvChecked(false);
      await refreshData();
      setRightTab('orders');
      setMessages((prev) => [
        ...prev,
        {
          id: `placed-${Date.now()}`,
          role: 'assistant',
          content: `Confirmed! Order **${order.order_id}** from **${order.restaurant_name}** placed for **₹${order.total.toFixed(2)}** (ETA ~${order.eta_minutes} mins).`,
        },
      ]);
    } catch (err) {
      setActionError(err.message);
    }
  };

  const handleCancelOrder = async (orderId) => {
    setActionError('');
    try {
      await apiFetch(`/api/orders/${orderId}/cancel`, { method: 'POST', body: JSON.stringify({ reason: 'User cancelled' }) });
      await refreshData();
    } catch (err) {
      setActionError(err.message);
    }
  };

  const handleAdvanceOrder = async (orderId) => {
    setActionError('');
    try {
      await apiFetch(`/api/orders/${orderId}/advance`, { method: 'POST' });
      await refreshData();
    } catch (err) {
      setActionError(err.message);
    }
  };

  const handleLogout = async () => {
    try { await apiFetch('/api/auth/logout', { method: 'POST' }); } catch {}
    setStoredToken('');
    setUser(null);
    setMessages([]);
    setConversationId(null);
  };

  if (booting) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-stone-50 text-stone-500 text-sm">
        Loading Twiggy Genie...
      </div>
    );
  }

  if (!user) {
    return <AuthScreen onAuthenticated={(u) => setUser(u)} />;
  }

  return (
    <div className="h-screen flex flex-col bg-stone-50">
      {/* Top Navbar */}
      <header className="h-14 shrink-0 bg-white border-b border-stone-200 px-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 font-bold text-stone-900">
            <span className="w-8 h-8 rounded-xl bg-gradient-to-br from-orange-500 to-amber-500 text-white flex items-center justify-center">
              <Sparkles className="w-4 h-4" />
            </span>
            Twiggy Genie
          </div>
          <div className="hidden md:flex items-center gap-1.5 text-xs">
            <span className="px-2 py-0.5 rounded-full bg-orange-50 text-orange-700 border border-orange-200 font-medium inline-flex items-center gap-1">
              <MapPin className="w-3 h-3" /> {user.city}
            </span>
            <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 font-medium uppercase">
              {user.diet}
            </span>
            {(user.allergens || []).map((a) => (
              <span key={a} className="px-2 py-0.5 rounded-full bg-red-50 text-red-700 border border-red-200 font-medium">
                no {a}
              </span>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            onClick={() => setVoiceOut((v) => !v)}
            title="Toggle voice output"
            className={`p-2 rounded-xl border text-xs transition ${
              voiceOut ? 'bg-orange-50 border-orange-300 text-orange-700' : 'border-stone-200 text-stone-600 hover:bg-stone-100'
            }`}
          >
            {voiceOut ? <Volume2 className="w-4 h-4" /> : <VolumeX className="w-4 h-4" />}
          </button>
          <button
            onClick={() => setShowProfile(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-stone-200 hover:bg-stone-100 text-xs font-medium text-stone-700"
          >
            <Settings className="w-3.5 h-3.5" /> Profile
          </button>
          <button
            onClick={handleLogout}
            className="p-2 rounded-xl border border-stone-200 hover:bg-red-50 hover:text-red-600 text-stone-600"
            title="Sign out"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* Main Split Workspace */}
      <div className="flex-1 min-h-0 grid lg:grid-cols-[1fr_400px]">
        {/* Chat Column */}
        <main className="flex flex-col min-h-0 bg-stone-50">
          {/* Quick Time-of-Day + Usual chips */}
          <div className="px-4 py-2.5 bg-white/70 border-b border-stone-200 flex items-center gap-2 overflow-x-auto text-xs shrink-0">
            {suggestions && (
              <span className="text-stone-500 font-medium shrink-0 inline-flex items-center gap-1">
                <Clock className="w-3.5 h-3.5 text-orange-500" /> {suggestions.greeting}
              </span>
            )}
            {usuals.length > 0 && (
              <button
                onClick={() => sendMessage('Order my usual')}
                className="shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-amber-100 hover:bg-amber-200 text-amber-800 font-medium"
              >
                <RotateCcw className="w-3 h-3" /> My usual ({usuals[0].dish_name})
              </button>
            )}
            {(suggestions?.prompt_hint ? [suggestions.prompt_hint] : []).map((hint) => (
              <button
                key={hint}
                onClick={() => sendMessage(hint)}
                className="shrink-0 px-2.5 py-1 rounded-full bg-orange-50 hover:bg-orange-100 border border-orange-200 text-orange-700 font-medium"
              >
                {hint}
              </button>
            ))}
            {[
              'Spicy food under ₹300',
              'Make it two',
              'Swap for less spicy',
              'Order it',
            ].map((chip) => (
              <button
                key={chip}
                onClick={() => sendMessage(chip)}
                className="shrink-0 px-2.5 py-1 rounded-full bg-stone-100 hover:bg-stone-200 text-stone-700"
              >
                {chip}
              </button>
            ))}
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto px-4 py-5 space-y-4">
            <div className="max-w-3xl mx-auto space-y-4">
              {messages.map((m) =>
                m.role === 'system' ? (
                  <div key={m.id} className="flex justify-center">
                    <div className="px-3 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs inline-flex items-center gap-1.5">
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <FormattedText text={m.content} />
                    </div>
                  </div>
                ) : (
                  <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                    <div
                      className={`max-w-[85%] rounded-2xl px-4 py-3 shadow-xs ${
                        m.role === 'user'
                          ? 'bg-orange-500 text-white'
                          : 'bg-white border border-stone-200 text-stone-800'
                      }`}
                    >
                      <FormattedText text={m.content || (m.streaming ? 'Thinking...' : '')} />
                      {m.role === 'assistant' && <ToolTrace trace={m.tool_trace} />}
                      {m.meta && (
                        <div className="mt-1.5 text-[10px] text-stone-400 flex items-center gap-2">
                          <span>{m.meta.model}</span>
                          <span>· {m.meta.tool_calls} tool call(s)</span>
                          <span>· {m.meta.latency_ms}ms</span>
                        </div>
                      )}
                    </div>
                  </div>
                )
              )}
              <div ref={chatEndRef} />
            </div>
          </div>

          {/* Composer */}
          <div className="p-4 bg-white border-t border-stone-200 shrink-0">
            {(listening || voiceStatus) && (
              <div className="max-w-3xl mx-auto mb-2 px-3 py-1.5 rounded-lg bg-orange-50 border border-orange-200 text-orange-800 text-xs flex items-center justify-between gap-2">
                <span className="truncate">{voiceStatus || 'Listening...'}</span>
                <select
                  value={voiceLang}
                  onChange={(e) => setVoiceLang(e.target.value)}
                  className="bg-white border border-orange-200 rounded px-1.5 py-0.5 text-[11px] shrink-0"
                  title="Speech recognition language"
                >
                  <option value="en-IN">English (IN)</option>
                  <option value="en-US">English (US)</option>
                  <option value="hi-IN">Hindi / Hinglish</option>
                </select>
              </div>
            )}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                setVoiceStatus('');
                sendMessage();
              }}
              className="max-w-3xl mx-auto flex items-center gap-2"
            >
              <button
                type="button"
                onClick={toggleVoiceInput}
                title={listening ? 'Stop listening' : 'Speak your order'}
                className={`p-2.5 rounded-xl border transition ${
                  listening
                    ? 'bg-red-500 border-red-500 text-white animate-pulse'
                    : 'bg-stone-50 border-stone-200 text-stone-600 hover:bg-stone-100'
                }`}
              >
                {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
              </button>
              <input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                disabled={streaming}
                placeholder='Ask Genie: "spicy veg under ₹300 in 30 mins" or "haan confirm karo"...'
                className="flex-1 px-4 py-2.5 rounded-xl border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-orange-500"
              />
              <button
                type="submit"
                disabled={streaming || !input.trim()}
                className="px-4 py-2.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold text-sm inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                <Send className="w-4 h-4" /> Send
              </button>
            </form>
          </div>
        </main>

        {/* Right Live Panel */}
        <aside className="border-l border-stone-200 bg-white flex flex-col min-h-0">
          <div className="grid grid-cols-3 border-b border-stone-200 text-xs font-semibold shrink-0">
            {[
              { id: 'cart', label: `Cart (${cart.item_count || 0})`, icon: ShoppingCart },
              { id: 'orders', label: `Orders (${orders.length})`, icon: PackageCheck },
              { id: 'group', label: 'Group', icon: Users },
            ].map((tab) => {
              const Icon = tab.icon;
              return (
                <button
                  key={tab.id}
                  onClick={() => setRightTab(tab.id)}
                  className={`flex items-center justify-center gap-1.5 py-3 border-b-2 transition ${
                    rightTab === tab.id
                      ? 'border-orange-500 text-orange-600 bg-orange-50/40'
                      : 'border-transparent text-stone-500 hover:text-stone-800'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" /> {tab.label}
                </button>
              );
            })}
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {actionError && (
              <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs flex items-start gap-2">
                <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{actionError}</span>
              </div>
            )}

            {rightTab === 'cart' && (
              <>
                {cart.items?.length === 0 ? (
                  <div className="text-center py-12 text-stone-400 text-sm">
                    <ShoppingCart className="w-10 h-10 mx-auto mb-2 text-stone-300" />
                    Your cart is empty.
                  </div>
                ) : (
                  <div className="space-y-3">
                    {cart.restaurant && (
                      <div className="text-xs text-stone-500 font-medium">
                        From <strong className="text-stone-900">{cart.restaurant.name}</strong> · ETA ~{cart.eta_minutes} mins
                      </div>
                    )}
                    {cart.items.map((item) => (
                      <div key={item.dish_id} className="rounded-xl border border-stone-200 p-3 flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-sm font-semibold text-stone-900 truncate">{item.name}</div>
                          <div className="text-xs text-stone-500">
                            ₹{item.unit_price.toFixed(0)} · {item.veg_type}
                            {item.jain_friendly ? ' · Jain' : ''}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <button
                            onClick={() => handleQtyChange(item.dish_id, item.quantity - 1)}
                            className="w-6 h-6 rounded-lg border border-stone-300 flex items-center justify-center hover:bg-stone-100"
                          >
                            {item.quantity === 1 ? <Trash2 className="w-3 h-3 text-red-500" /> : <Minus className="w-3 h-3" />}
                          </button>
                          <span className="w-5 text-center text-xs font-bold">{item.quantity}</span>
                          <button
                            onClick={() => handleQtyChange(item.dish_id, item.quantity + 1)}
                            className="w-6 h-6 rounded-lg border border-stone-300 flex items-center justify-center hover:bg-stone-100"
                          >
                            <Plus className="w-3 h-3" />
                          </button>
                        </div>
                      </div>
                    ))}

                    <div className="rounded-xl bg-stone-50 border border-stone-200 p-3 text-xs space-y-1">
                      <div className="flex justify-between text-stone-600"><span>Subtotal</span><span>₹{cart.subtotal.toFixed(2)}</span></div>
                      <div className="flex justify-between text-stone-600"><span>Delivery ({cart.distance_km} km)</span><span>₹{cart.delivery_fee.toFixed(2)}</span></div>
                      <div className="flex justify-between text-stone-600"><span>Platform Fee</span><span>₹{cart.platform_fee.toFixed(2)}</span></div>
                      <div className="flex justify-between text-stone-600"><span>GST (5%)</span><span>₹{cart.taxes.toFixed(2)}</span></div>
                      <div className="pt-1.5 mt-1 border-t border-stone-200 flex justify-between font-bold text-sm text-stone-900">
                        <span>Total</span><span>₹{cart.total.toFixed(2)}</span>
                      </div>
                    </div>

                    {!preview && (
                      <button
                        onClick={handlePreviewOrder}
                        className="w-full py-2.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold text-sm transition"
                      >
                        Preview Order &amp; Get Confirmation ID
                      </button>
                    )}
                  </div>
                )}

                {preview && (
                  <div className="rounded-2xl border-2 border-orange-400 bg-orange-50/50 p-4 space-y-3">
                    <div className="font-bold text-sm text-orange-900">Order Preview Ready</div>
                    <div className="text-[11px] font-mono bg-white border border-orange-200 rounded-lg px-2 py-1 text-stone-700 break-all">
                      ID: {preview.confirmation_id}
                    </div>
                    <div className="text-xs text-stone-700 space-y-0.5">
                      <div>Restaurant: <strong>{preview.restaurant?.name}</strong></div>
                      <div>Deliver to: <strong>{preview.delivery_address}</strong></div>
                      <div>Final Total: <strong>₹{Number(preview.total).toFixed(2)}</strong> · ETA ~{preview.eta_minutes} mins</div>
                    </div>
                    {preview.high_value_warning && (
                      <label className="flex items-start gap-2 p-2.5 rounded-lg bg-amber-100 border border-amber-300 text-amber-900 text-xs cursor-pointer">
                        <input
                          type="checkbox"
                          checked={hvChecked}
                          onChange={(e) => setHvChecked(e.target.checked)}
                          className="mt-0.5"
                        />
                        <span>This order exceeds ₹2,000. I explicitly re-confirm placing this high-value order.</span>
                      </label>
                    )}
                    {preview.budget_warning && !preview.high_value_warning && (
                      <div className="p-2 rounded-lg bg-amber-50 border border-amber-300 text-amber-800 text-xs">
                        {preview.budget_warning}
                      </div>
                    )}
                    <button
                      onClick={handleConfirmOrder}
                      disabled={preview.high_value_warning && !hvChecked}
                      className="w-full py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-sm disabled:opacity-50"
                    >
                      Confirm &amp; Place Order (₹{Number(preview.total).toFixed(2)})
                    </button>
                  </div>
                )}
              </>
            )}

            {rightTab === 'orders' && (
              <OrderTracker
                orders={orders}
                onCancel={handleCancelOrder}
                onAdvance={handleAdvanceOrder}
              />
            )}

            {rightTab === 'group' && (
              <GroupOrderPanel initialCode={initialGroupCode} user={user} />
            )}
          </div>
        </aside>
      </div>

      {showProfile && (
        <ProfileModal
          user={user}
          onClose={() => setShowProfile(false)}
          onSaved={(updated) => {
            setUser(updated);
            refreshData();
          }}
        />
      )}
    </div>
  );
}
