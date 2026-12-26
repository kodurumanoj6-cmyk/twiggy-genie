const API_BASE = '';

export function getStoredToken() {
  return localStorage.getItem('twiggy_genie_token') || '';
}

export function setStoredToken(token) {
  if (token) localStorage.setItem('twiggy_genie_token', token);
  else localStorage.removeItem('twiggy_genie_token');
}

export async function apiFetch(path, options = {}) {
  const token = getStoredToken();
  const headers = {
    'Content-Type': 'application/json',
    ...(options.headers || {}),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(data.message || data.detail || `Request failed (${res.status})`);
    err.status = res.status;
    err.code = data.error;
    err.data = data;
    throw err;
  }
  return data;
}

/**
 * Stream chat responses from POST /api/chat (SSE).
 * Calls onEvent(eventName, payload) for `tool`, `token`, and `done`.
 */
export async function streamChat({ message, conversationId, highValueConfirmed = false }, onEvent) {
  const token = getStoredToken();
  const res = await fetch(`${API_BASE}/api/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      message,
      conversation_id: conversationId || null,
      high_value_confirmed: highValueConfirmed,
    }),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || data.message || `Chat error (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let boundary = buffer.indexOf('\n\n');
    while (boundary !== -1) {
      const rawEvent = buffer.slice(0, boundary).trim();
      buffer = buffer.slice(boundary + 2);

      let eventName = 'message';
      let dataLine = '';
      for (const line of rawEvent.split('\n')) {
        if (line.startsWith('event:')) eventName = line.slice(6).trim();
        else if (line.startsWith('data:')) dataLine += line.slice(5).trim();
      }
      if (dataLine) {
        try {
          onEvent(eventName, JSON.parse(dataLine));
        } catch {
          // ignore malformed event chunk
        }
      }
      boundary = buffer.indexOf('\n\n');
    }
  }
}

export const ALLERGEN_OPTIONS = [
  { id: 'peanut', label: 'Peanuts' },
  { id: 'tree_nut', label: 'Tree Nuts' },
  { id: 'dairy', label: 'Dairy' },
  { id: 'egg', label: 'Egg' },
  { id: 'gluten', label: 'Gluten' },
  { id: 'shellfish', label: 'Shellfish' },
  { id: 'soy', label: 'Soy' },
];

export const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune'];

export const DIET_OPTIONS = [
  { id: 'veg', label: 'Vegetarian' },
  { id: 'jain', label: 'Jain' },
  { id: 'eggetarian', label: 'Eggetarian' },
  { id: 'nonveg', label: 'Non-Veg' },
];
