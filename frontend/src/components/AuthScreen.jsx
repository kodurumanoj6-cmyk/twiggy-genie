import React, { useState } from 'react';
import { Sparkles, ShieldCheck, KeyRound, ArrowRight } from 'lucide-react';
import { ALLERGEN_OPTIONS, CITIES, DIET_OPTIONS, apiFetch, setStoredToken } from '../api';

export default function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login'); // login | signup | token
  const [email, setEmail] = useState('demo@twiggygenie.app');
  const [password, setPassword] = useState('TwiggyDemo123!');
  const [name, setName] = useState('');
  const [city, setCity] = useState('Bengaluru');
  const [address, setAddress] = useState('100 Feet Road, Indiranagar');
  const [diet, setDiet] = useState('veg');
  const [allergens, setAllergens] = useState(['peanut']);
  const [budget, setBudget] = useState('500');
  const [evalTokenInput, setEvalTokenInput] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const toggleAllergen = (id) => {
    setAllergens((prev) => (prev.includes(id) ? prev.filter((a) => a !== id) : [...prev, id]));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      if (mode === 'login') {
        const res = await apiFetch('/api/auth/login', {
          method: 'POST',
          body: JSON.stringify({ email, password }),
        });
        setStoredToken(res.token);
        onAuthenticated(res.user);
      } else if (mode === 'signup') {
        const res = await apiFetch('/api/auth/signup', {
          method: 'POST',
          body: JSON.stringify({
            email,
            password,
            name: name || email.split('@')[0],
            city,
            address,
            diet,
            allergens,
            default_budget: Number(budget) || 500,
          }),
        });
        setStoredToken(res.token);
        onAuthenticated(res.user);
      } else {
        setStoredToken(evalTokenInput.trim());
        const user = await apiFetch('/api/profile');
        onAuthenticated(user);
      }
    } catch (err) {
      if (mode === 'token') setStoredToken('');
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleQuickDemo = async () => {
    setError('');
    setLoading(true);
    try {
      const res = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: 'demo@twiggygenie.app', password: 'TwiggyDemo123!' }),
      });
      setStoredToken(res.token);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-orange-50 via-stone-50 to-amber-50 flex items-center justify-center p-4">
      <div className="max-w-4xl w-full grid md:grid-cols-2 bg-white rounded-3xl shadow-xl border border-stone-200 overflow-hidden">
        {/* Left Brand Panel */}
        <div className="bg-gradient-to-br from-orange-500 to-amber-600 p-8 text-white flex flex-col justify-between">
          <div>
            <div className="inline-flex items-center gap-2 bg-white/15 backdrop-blur-sm px-3 py-1.5 rounded-full text-sm font-medium mb-6">
              <Sparkles className="w-4 h-4" />
              Twiggy Genie · MCP Platform
            </div>
            <h1 className="text-3xl font-bold leading-tight mb-3">
              Order food safely with natural language.
            </h1>
            <p className="text-orange-100 text-sm leading-relaxed">
              Backed by 120 restaurants, 3,000 dishes, deterministic backend safety guardrails,
              remote Streamable HTTP MCP tools at <code className="bg-white/20 px-1.5 py-0.5 rounded">/mcp</code>,
              and mandatory order confirmation.
            </p>
          </div>
          <div className="space-y-3 mt-8 text-sm">
            <div className="flex items-start gap-2.5">
              <ShieldCheck className="w-5 h-5 shrink-0 mt-0.5 text-amber-200" />
              <span>Allergen, Jain/Veg/Egg diet, ₹2,000 budget gate &amp; prompt-injection protection enforced in backend code.</span>
            </div>
            <div className="flex items-start gap-2.5">
              <KeyRound className="w-5 h-5 shrink-0 mt-0.5 text-amber-200" />
              <span>One-time expiring confirmation IDs verified atomically before any order is placed.</span>
            </div>
          </div>
        </div>

        {/* Right Form Panel */}
        <div className="p-8">
          <div className="flex gap-1 bg-stone-100 p-1 rounded-xl mb-6 text-sm font-medium">
            {[
              { id: 'login', label: 'Log in' },
              { id: 'signup', label: 'Sign up' },
              { id: 'token', label: 'Eval Token' },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => { setMode(tab.id); setError(''); }}
                className={`flex-1 py-2 rounded-lg transition ${
                  mode === tab.id ? 'bg-white shadow text-orange-600' : 'text-stone-600 hover:text-stone-900'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {error && (
            <div className="mb-4 p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 text-sm">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-3.5">
            {mode === 'token' ? (
              <div>
                <label className="block text-xs font-medium text-stone-600 mb-1">Bearer Token (from /api/eval/token)</label>
                <input
                  type="text"
                  required
                  value={evalTokenInput}
                  onChange={(e) => setEvalTokenInput(e.target.value)}
                  placeholder="tg_..."
                  className="w-full px-3.5 py-2.5 rounded-xl border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-orange-500"
                />
              </div>
            ) : (
              <>
                {mode === 'signup' && (
                  <div>
                    <label className="block text-xs font-medium text-stone-600 mb-1">Full Name</label>
                    <input
                      type="text"
                      required
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Riya Sharma"
                      className="w-full px-3.5 py-2 rounded-xl border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-orange-500"
                    />
                  </div>
                )}
                <div>
                  <label className="block text-xs font-medium text-stone-600 mb-1">Email</label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="w-full px-3.5 py-2 rounded-xl border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-orange-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-stone-600 mb-1">Password</label>
                  <input
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full px-3.5 py-2 rounded-xl border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-orange-500"
                  />
                </div>
                {mode === 'signup' && (
                  <>
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-xs font-medium text-stone-600 mb-1">City</label>
                        <select
                          value={city}
                          onChange={(e) => setCity(e.target.value)}
                          className="w-full px-3 py-2 rounded-xl border border-stone-300 text-sm bg-white"
                        >
                          {CITIES.map((c) => <option key={c} value={c}>{c}</option>)}
                        </select>
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-stone-600 mb-1">Diet</label>
                        <select
                          value={diet}
                          onChange={(e) => setDiet(e.target.value)}
                          className="w-full px-3 py-2 rounded-xl border border-stone-300 text-sm bg-white"
                        >
                          {DIET_OPTIONS.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}
                        </select>
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block text-xs font-medium text-stone-600 mb-1">Delivery Address</label>
                        <input
                          type="text"
                          value={address}
                          onChange={(e) => setAddress(e.target.value)}
                          className="w-full px-3 py-2 rounded-xl border border-stone-300 text-sm"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-stone-600 mb-1">Default Budget (₹)</label>
                        <input
                          type="number"
                          min="100"
                          value={budget}
                          onChange={(e) => setBudget(e.target.value)}
                          className="w-full px-3 py-2 rounded-xl border border-stone-300 text-sm"
                        />
                      </div>
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-stone-600 mb-1.5">Allergens to avoid</label>
                      <div className="flex flex-wrap gap-1.5">
                        {ALLERGEN_OPTIONS.map((alg) => (
                          <button
                            key={alg.id}
                            type="button"
                            onClick={() => toggleAllergen(alg.id)}
                            className={`px-2.5 py-1 rounded-full text-xs border transition ${
                              allergens.includes(alg.id)
                                ? 'bg-red-50 border-red-400 text-red-700 font-medium'
                                : 'bg-stone-50 border-stone-200 text-stone-600 hover:bg-stone-100'
                            }`}
                          >
                            {alg.label}
                          </button>
                        ))}
                      </div>
                    </div>
                  </>
                )}
              </>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold text-sm transition disabled:opacity-50"
            >
              {loading ? 'Please wait...' : mode === 'login' ? 'Sign In' : mode === 'signup' ? 'Create Account' : 'Connect Token'}
              <ArrowRight className="w-4 h-4" />
            </button>
          </form>

          {mode === 'login' && (
            <div className="mt-5 pt-5 border-t border-stone-200">
              <button
                type="button"
                onClick={handleQuickDemo}
                disabled={loading}
                className="w-full py-2 rounded-xl bg-amber-50 hover:bg-amber-100 border border-amber-200 text-amber-800 text-sm font-medium transition"
              >
                Try Demo Account (Veg · No Peanuts · Bengaluru)
              </button>
              <p className="text-[11px] text-stone-500 text-center mt-2">
                demo@twiggygenie.app / TwiggyDemo123!
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
