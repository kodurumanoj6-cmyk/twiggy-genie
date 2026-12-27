import React, { useState } from 'react';
import { X, ShieldCheck, RotateCcw } from 'lucide-react';
import { ALLERGEN_OPTIONS, CITIES, DIET_OPTIONS, apiFetch } from '../api';

export default function ProfileModal({ user, onClose, onSaved }) {
  const [name, setName] = useState(user.name || '');
  const [city, setCity] = useState(user.city || 'Bengaluru');
  const [address, setAddress] = useState(user.address || '');
  const [diet, setDiet] = useState(user.diet || 'veg');
  const [allergens, setAllergens] = useState(user.allergens || []);
  const [budget, setBudget] = useState(user.default_budget || 500);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const toggleAllergen = (id) => {
    setAllergens((prev) => (prev.includes(id) ? prev.filter((a) => a !== id) : [...prev, id]));
  };

  const resetDefaults = () => {
    setName(user.email === 'demo@twiggygenie.app' ? 'Aarav Demo' : (user.name || 'Guest'));
    setCity('Bengaluru');
    setAddress('Bengaluru City Center');
    setDiet('veg');
    setAllergens([]);
    setBudget(500);
    setError('');
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError('');
    try {
      const updated = await apiFetch('/api/profile', {
        method: 'PUT',
        body: JSON.stringify({
          name: name.trim() || user.name,
          city,
          address,
          diet,
          allergens,
          default_budget: Number(budget) || null,
        }),
      });
      onSaved(updated);
      onClose();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-stone-200 p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-orange-500" />
            <h2 className="font-bold text-lg">Safety &amp; Profile Settings</h2>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-stone-100">
            <X className="w-4 h-4" />
          </button>
        </div>

        {error && <div className="mb-3 p-2.5 rounded-lg bg-red-50 text-red-700 text-xs">{error}</div>}

        <form onSubmit={handleSave} className="space-y-3.5 text-sm">
          <div>
            <label className="block text-xs font-medium text-stone-600 mb-1">Name</label>
            <input value={name} onChange={(e) => setName(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-stone-300" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-stone-600 mb-1">City</label>
              <select value={city} onChange={(e) => setCity(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-stone-300 bg-white">
                {CITIES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-stone-600 mb-1">Diet Preference</label>
              <select value={diet} onChange={(e) => setDiet(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-stone-300 bg-white">
                {DIET_OPTIONS.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}
              </select>
            </div>
          </div>
          <div>
            <label className="block text-xs font-medium text-stone-600 mb-1">Delivery Address</label>
            <input value={address} onChange={(e) => setAddress(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-stone-300" />
          </div>
          <div>
            <label className="block text-xs font-medium text-stone-600 mb-1">Default Budget (₹)</label>
            <input type="number" min="100" value={budget} onChange={(e) => setBudget(e.target.value)} className="w-full px-3 py-2 rounded-xl border border-stone-300" />
          </div>
          <div>
            <label className="block text-xs font-medium text-stone-600 mb-1.5">Allergens (hard-blocked in backend)</label>
            <div className="flex flex-wrap gap-1.5">
              {ALLERGEN_OPTIONS.map((alg) => (
                <button
                  key={alg.id}
                  type="button"
                  onClick={() => toggleAllergen(alg.id)}
                  className={`px-2.5 py-1 rounded-full text-xs border transition ${
                    allergens.includes(alg.id)
                      ? 'bg-red-50 border-red-400 text-red-700 font-medium'
                      : 'bg-stone-50 border-stone-200 text-stone-600'
                  }`}
                >
                  {alg.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex items-center justify-between pt-1">
            <button
              type="button"
              onClick={resetDefaults}
              className="inline-flex items-center gap-1 text-xs font-medium text-stone-500 hover:text-orange-600"
            >
              <RotateCcw className="w-3.5 h-3.5" /> Reset to defaults
            </button>
          </div>

          <div className="flex gap-2 pt-1">
            <button type="button" onClick={onClose} className="flex-1 py-2 rounded-xl border border-stone-300 font-medium text-stone-700 hover:bg-stone-50">
              Cancel
            </button>
            <button type="submit" disabled={saving} className="flex-1 py-2 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold disabled:opacity-50">
              {saving ? 'Saving...' : 'Save Preferences'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
