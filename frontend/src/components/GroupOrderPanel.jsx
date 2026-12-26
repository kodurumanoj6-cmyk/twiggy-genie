import React, { useState } from 'react';
import { Users, Copy, Check, Plus } from 'lucide-react';
import { apiFetch } from '../api';

export default function GroupOrderPanel({ initialCode = '', user }) {
  const [title, setTitle] = useState('Team Lunch');
  const [shareCode, setShareCode] = useState(initialCode);
  const [lookupCode, setLookupCode] = useState(initialCode);
  const [group, setGroup] = useState(null);
  const [participant, setParticipant] = useState(user?.name || '');
  const [dishId, setDishId] = useState('D0001');
  const [qty, setQty] = useState(1);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState('');

  const createGroup = async () => {
    setError('');
    try {
      const g = await apiFetch('/api/group-orders', {
        method: 'POST',
        body: JSON.stringify({ title }),
      });
      setGroup(g);
      setShareCode(g.share_code);
      setLookupCode(g.share_code);
    } catch (err) {
      setError(err.message);
    }
  };

  const loadGroup = async () => {
    if (!lookupCode.trim()) return;
    setError('');
    try {
      const g = await apiFetch(`/api/group-orders/${lookupCode.trim().toUpperCase()}`);
      setGroup(g);
      setShareCode(g.share_code);
    } catch (err) {
      setError(err.message);
    }
  };

  const addItem = async (e) => {
    e.preventDefault();
    if (!group) return;
    setError('');
    try {
      const g = await apiFetch(`/api/group-orders/${group.share_code}/items`, {
        method: 'POST',
        body: JSON.stringify({
          participant_name: participant || 'Guest',
          dish_id: dishId.trim().toUpperCase(),
          quantity: Number(qty) || 1,
        }),
      });
      setGroup(g);
    } catch (err) {
      setError(err.message);
    }
  };

  const copyLink = () => {
    const url = `${window.location.origin}/?group=${shareCode}`;
    navigator.clipboard?.writeText(url);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="space-y-4 text-sm">
      <div className="rounded-2xl border border-stone-200 bg-white p-4 space-y-3">
        <div className="flex items-center gap-2 font-semibold text-stone-900">
          <Users className="w-4 h-4 text-orange-500" />
          Group Ordering (Shared Link)
        </div>
        <div className="flex gap-2">
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Group order title"
            className="flex-1 px-3 py-1.5 rounded-xl border border-stone-300 text-xs"
          />
          <button
            onClick={createGroup}
            className="px-3 py-1.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-semibold"
          >
            Create
          </button>
        </div>
        <div className="flex gap-2 pt-2 border-t border-stone-100">
          <input
            value={lookupCode}
            onChange={(e) => setLookupCode(e.target.value.toUpperCase())}
            placeholder="Join code (e.g. AB12CD34)"
            className="flex-1 px-3 py-1.5 rounded-xl border border-stone-300 text-xs font-mono"
          />
          <button
            onClick={loadGroup}
            className="px-3 py-1.5 rounded-xl bg-stone-800 hover:bg-stone-900 text-white text-xs font-semibold"
          >
            Join
          </button>
        </div>
      </div>

      {error && <div className="p-2.5 rounded-xl bg-red-50 border border-red-200 text-red-700 text-xs">{error}</div>}

      {group && (
        <div className="rounded-2xl border border-orange-200 bg-orange-50/40 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <div className="font-bold text-stone-900">{group.title}</div>
              <div className="text-xs text-stone-500">
                Code: <span className="font-mono font-semibold text-orange-700">{group.share_code}</span> · {group.participant_count} participant(s)
              </div>
            </div>
            <button
              onClick={copyLink}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white border border-stone-300 text-xs font-medium hover:bg-stone-50"
            >
              {copied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
              {copied ? 'Copied!' : 'Share Link'}
            </button>
          </div>

          {group.items.length > 0 ? (
            <div className="space-y-1.5 text-xs bg-white rounded-xl p-3 border border-stone-200">
              {group.items.map((it) => (
                <div key={it.id} className="flex justify-between">
                  <span>
                    <strong className="text-orange-700">{it.participant_name}:</strong> {it.quantity}× {it.dish_name}
                  </span>
                  <span className="font-medium">₹{it.line_total.toFixed(0)}</span>
                </div>
              ))}
              <div className="pt-1.5 border-t border-stone-100 flex justify-between font-bold text-stone-900">
                <span>Group Subtotal</span>
                <span>₹{group.subtotal.toFixed(2)}</span>
              </div>
            </div>
          ) : (
            <p className="text-xs text-stone-500">No items added yet. Invite friends or add a dish below!</p>
          )}

          <form onSubmit={addItem} className="grid grid-cols-[1fr_92px_58px_auto] gap-1.5">
            <input
              value={participant}
              onChange={(e) => setParticipant(e.target.value)}
              placeholder="Name"
              className="px-2 py-1.5 rounded-lg border border-stone-300 text-xs bg-white min-w-0"
            />
            <input
              value={dishId}
              onChange={(e) => setDishId(e.target.value.toUpperCase())}
              placeholder="Dish ID"
              className="px-2 py-1.5 rounded-lg border border-stone-300 text-xs font-mono bg-white"
            />
            <input
              type="number"
              min="1"
              max="20"
              value={qty}
              onChange={(e) => setQty(e.target.value)}
              className="px-2 py-1.5 rounded-lg border border-stone-300 text-xs bg-white"
            />
            <button
              type="submit"
              className="inline-flex items-center justify-center gap-1 px-2.5 py-1.5 rounded-lg bg-orange-500 hover:bg-orange-600 text-white text-xs font-semibold"
            >
              <Plus className="w-3.5 h-3.5" /> Add
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
