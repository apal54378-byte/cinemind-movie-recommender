/* ============================================================
   CineMind — API client (talks to FastAPI backend)
   ============================================================ */

const API = {
  // Leave BASE as null to auto-detect: if the page is served by the
  // FastAPI backend itself, same-origin paths are used (works on any
  // port). When the frontend is opened as a plain static preview
  // (IDE live preview / Live Server, etc.), requests automatically go
  // to the backend at http://127.0.0.1:8000. Set BASE explicitly to
  // override the fallback (e.g. a deployed backend URL).
  BASE: null,
  _basePromise: null,

  async _resolveBase() {
    if (this.BASE != null) return this.BASE;
    if (this._basePromise) return this._basePromise;
    this._basePromise = (async () => {
      // Is this page already served by the backend? Then /api works same-origin.
      try {
        const res = await fetch('/api', { method: 'GET' });
        // Only trust it as the backend if it returns actual JSON — a static
        // server could answer 200 with the index.html for any unknown path.
        const ct = (res.headers.get('content-type') || '').toLowerCase();
        if (res.ok && ct.includes('application/json')) return '';
      } catch (_) {}
      // Not same-origin → static preview → call the FastAPI backend directly.
      // Keep the hostname the page was opened with so the HttpOnly session
      // cookie stays same-site (localhost vs 127.0.0.1 are different sites).
      const host = (window.location && window.location.hostname) || '127.0.0.1';
      return 'http://' + (host === 'localhost' ? 'localhost' : '127.0.0.1') + ':8000';
    })();
    return this._basePromise;
  },

  _csrfToken() {
    return (window.Auth && window.Auth.csrfToken) || '';
  },

  async _fetch(path, options = {}) {
    try {
      const base = await this._resolveBase();
      const method = (options.method || 'GET').toUpperCase();
      const opts = {
        credentials: 'include',
        ...options,
        headers: { ...(options.headers || {}) },
      };
      if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
        const token = this._csrfToken();
        if (token) opts.headers['X-CSRF-Token'] = token;
      }
      const res = await fetch(base + path, opts);
      if (!res.ok) {
        let detail = `HTTP ${res.status}`;
        try {
          const j = await res.json();
          detail = j.detail || detail;
        } catch (_) {}
        if (res.status === 401 && !path.startsWith('/auth/')) {
          window.dispatchEvent(new CustomEvent('cinemind:unauthorized'));
        }
        const error = new Error(detail);
        error.status = res.status;
        throw error;
      }
      if (res.status === 204) return null;
      return await res.json();
    } catch (err) {
      // Network errors (server not running) also land here
      if (err.message === 'Failed to fetch') {
        throw new Error('Cannot reach backend. Is it running at http://127.0.0.1:8000?');
      }
      throw err;
    }
  },

  // ---- Authentication ----
  async authMe() {
    return this._fetch('/auth/me');
  },

  async register(email, username, password) {
    return this._fetch('/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, username, password }),
    });
  },

  async login(email, password) {
    return this._fetch('/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
  },

  async logout() {
    return this._fetch('/auth/logout', { method: 'POST' });
  },

  async sessions() {
    return this._fetch('/auth/sessions');
  },

  async changePassword(currentPassword, newPassword, confirmPassword) {
    return this._fetch('/auth/change-password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
        confirm_password: confirmPassword,
      }),
    });
  },

  async logoutAll() {
    return this._fetch('/auth/logout-all', { method: 'POST' });
  },

  async deleteAccount(currentPassword, confirmation) {
    return this._fetch('/auth/delete-account', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ current_password: currentPassword, confirmation }),
    });
  },

  async requestPasswordReset(email) {
    return this._fetch('/auth/password-reset/request', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });
  },

  async confirmPasswordReset(token, newPassword, confirmPassword) {
    return this._fetch('/auth/password-reset/confirm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        token,
        new_password: newPassword,
        confirm_password: confirmPassword,
      }),
    });
  },

  async confirmEmail(token) {
    return this._fetch('/auth/verify-email/confirm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    });
  },

  async resendVerification() {
    return this._fetch('/auth/verify-email/resend', { method: 'POST' });
  },

  async profile() {
    return this._fetch('/profile');
  },

  async profileUpdate(profile) {
    return this._fetch('/profile', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(profile),
    });
  },

  // GET /search?q=TITLE
  async search(query) {
    return this._fetch('/search?q=' + encodeURIComponent(query));
  },

  // GET /api — health check + catalogue info (movie count, embedding dim)
  async apiInfo() {
    return this._fetch('/api');
  },

  // GET /movies?limit=N&sort_by=...&genre=...&min_votes=...&lang=...&not_lang=...
  // opts: { genre, lang, notLang, minVotes, offset }  (all optional)
  async movies(limit = 60, sortBy = 'popularity', opts = {}) {
    let path = '/movies?limit=' + limit;
    if (sortBy) path += '&sort_by=' + encodeURIComponent(sortBy);
    if (opts.genre) path += '&genre=' + encodeURIComponent(opts.genre);
    if (opts.lang) path += '&lang=' + encodeURIComponent(opts.lang);
    if (opts.notLang) path += '&not_lang=' + encodeURIComponent(opts.notLang);
    if (opts.minVotes) path += '&min_votes=' + Number(opts.minVotes);
    if (opts.offset) path += '&offset=' + Number(opts.offset);
    return this._fetch(path);
  },

  // POST /recommend  {movie, n, personalized}
  async recommend(movie, n = 5, personalized = false) {
    return this._fetch('/recommend', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ movie, n, personalized: !!personalized }),
    });
  },

  // GET /movie/{movie_id}
  async movieDetails(movieId) {
    return this._fetch('/movie/' + encodeURIComponent(movieId));
  },

  // POST /chat  {message, history?, exclude_titles?, personalized?, last_recommendations?}
  async chat(message, history = [], excludeTitles = [], personalized = true,
             lastRecommendations = []) {
    return this._fetch('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message,
        history,
        exclude_titles: excludeTitles,
        personalized,
        last_recommendations: lastRecommendations,
      }),
    });
  },

  // ---- Watchlist ----
  async watchlist() {
    return this._fetch('/watchlist');
  },

  async watchlistCheck(movieId) {
    return this._fetch('/watchlist/check/' + encodeURIComponent(movieId));
  },

  async watchlistAdd(movieId) {
    return this._fetch('/watchlist/add', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ movie_id: String(movieId) }),
    });
  },

  async watchlistRemove(movieId) {
    return this._fetch('/watchlist/remove/' + encodeURIComponent(movieId), {
      method: 'DELETE',
    });
  },

  // ---- Preferences & Feedback ----
  async preferences() {
    return this._fetch('/preferences');
  },

  async feedback(movieId, action) {
    return this._fetch('/preferences/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ movie_id: String(movieId), action }),
    });
  },

  async prefsReset() {
    return this._fetch('/preferences/reset', { method: 'POST' });
  },

  // ---- Insights ----
  async insights() {
    return this._fetch('/insights');
  },

  async recentlyViewed(limit = 12) {
    return this._fetch(`/recently-viewed?limit=${encodeURIComponent(limit)}`);
  },

  // ---- Compare ----
  async compare(movies) {
    return this._fetch('/compare', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ movies }),
    });
  },

  // ---- What-If ----
  async whatIf(payload) {
    return this._fetch('/what-if', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  // ---- AI Discovery ----
  async aiDiscovery(query, n) {
    return this._fetch('/ai-discovery', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, n: n || 12 }),
    });
  },
};
