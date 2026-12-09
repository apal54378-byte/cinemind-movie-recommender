/* ============================================================
   CineMind — Authentication UI
   ============================================================
   - HttpOnly session cookie handled by the backend.
   - The CSRF token is kept in memory only (never localStorage).
   - Guests keep browsing with the legacy JSON-backed features.
   ============================================================ */

window.Auth = {
  user: null,
  csrfToken: '',
  _bound: false,
  _busy: false,
  _closeTimer: null,
  _guestKey: 'cinemind.guestSession',

  async init() {
    this._bind();
    this._handleUrlTokens();
    try {
      const data = await API.authMe();
      this._apply(data);
    } catch (_) {
      this._clear();
    }
    return this.user;
  },

  _bind() {
    if (this._bound) return;
    this._bound = true;

    const signIn = document.getElementById('authSignInBtn');
    const signOut = document.getElementById('authSignOutBtn');
    const close = document.getElementById('authCloseBtn');
    const modal = document.getElementById('authModal');
    const gatewayLogin = document.getElementById('gatewayLoginBtn');
    const gatewayRegister = document.getElementById('gatewayRegisterBtn');
    const gatewayGuest = document.getElementById('gatewayGuestBtn');
    const profileMenu = document.getElementById('profileMenuBtn');
    const dropdown = document.getElementById('profileDropdown');
    const openProfile = document.getElementById('openProfileBtn');
    const editProfile = document.getElementById('editProfileBtn');
    const accountSettings = document.getElementById('openAccountSettingsBtn');
    if (signIn) signIn.addEventListener('click', () => this.open('login'));
    if (signOut) signOut.addEventListener('click', () => this.logout());
    if (gatewayLogin) gatewayLogin.addEventListener('click', () => this.open('login'));
    if (gatewayRegister) gatewayRegister.addEventListener('click', () => this.open('register'));
    if (gatewayGuest) gatewayGuest.addEventListener('click', () => this.continueAsGuest());
    if (profileMenu) profileMenu.addEventListener('click', () => {
      const open = profileMenu.getAttribute('aria-expanded') !== 'true';
      profileMenu.setAttribute('aria-expanded', String(open));
      if (dropdown) dropdown.classList.toggle('hidden', !open);
    });
    if (openProfile) openProfile.addEventListener('click', () => {
      if (dropdown) dropdown.classList.add('hidden');
      if (profileMenu) profileMenu.setAttribute('aria-expanded', 'false');
      if (window.App && App.openProfile) App.openProfile(false);
    });
    if (editProfile) editProfile.addEventListener('click', () => {
      if (dropdown) dropdown.classList.add('hidden');
      if (profileMenu) profileMenu.setAttribute('aria-expanded', 'false');
      if (window.App && App.openProfile) App.openProfile(true);
    });
    if (accountSettings) accountSettings.addEventListener('click', () => {
      if (dropdown) dropdown.classList.add('hidden');
      if (profileMenu) profileMenu.setAttribute('aria-expanded', 'false');
      if (window.App && App.openAccountSettings) App.openAccountSettings();
    });
    document.addEventListener('click', event => {
      if (dropdown && profileMenu && !event.target.closest('#authUserChip')) {
        dropdown.classList.add('hidden');
        profileMenu.setAttribute('aria-expanded', 'false');
      }
    });
    if (close) close.addEventListener('click', () => this.close());
    if (modal) {
      modal.querySelectorAll('[data-auth-close]').forEach(el =>
        el.addEventListener('click', () => this.close())
      );
      modal.querySelectorAll('[data-auth-tab]').forEach(btn =>
        btn.addEventListener('click', () => this.setTab(btn.dataset.authTab))
      );
    }

    const loginForm = document.getElementById('authLoginForm');
    if (loginForm) loginForm.addEventListener('submit', e => {
      e.preventDefault();
      this.login();
    });
    const registerForm = document.getElementById('authRegisterForm');
    if (registerForm) registerForm.addEventListener('submit', e => {
      e.preventDefault();
      this.register();
    });

    const forgotLink = document.getElementById('authForgotLink');
    if (forgotLink) forgotLink.addEventListener('click', () => this.setMode('forgot'));
    const backToLogin = document.getElementById('authBackToLogin');
    if (backToLogin) backToLogin.addEventListener('click', () => this.setMode('login'));
    const resetCancel = document.getElementById('authResetCancel');
    if (resetCancel) resetCancel.addEventListener('click', () => this.setMode('login'));
    const forgotForm = document.getElementById('authForgotForm');
    if (forgotForm) forgotForm.addEventListener('submit', e => {
      e.preventDefault();
      this.requestReset();
    });
    const resetForm = document.getElementById('authResetForm');
    if (resetForm) resetForm.addEventListener('submit', e => {
      e.preventDefault();
      this.resetPassword();
    });

    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && modal && !modal.classList.contains('hidden')) {
        this.close();
      }
    });

    window.addEventListener('cinemind:unauthorized', () => {
      if (!this.user) return;
      this._clear();
      this.showGateway();
      Notifications.show('Your session expired. Please sign in again.', 'info');
      if (window.App && App._initialized && App.onAuthChanged) App.onAuthChanged('expired');
    });
  },

  open(tab = 'login') {
    const modal = document.getElementById('authModal');
    if (!modal) return;
    clearTimeout(this._closeTimer);
    modal.classList.remove('auth-closing');
    this.setTab(tab);
    modal.classList.remove('hidden');
    const focusMap = {
      register: 'authRegisterUsername',
      forgot: 'authForgotEmail',
      reset: 'authResetPassword',
    };
    const focus = document.getElementById(focusMap[tab] || 'authLoginEmail');
    if (focus) setTimeout(() => focus.focus(), 40);
  },

  close() {
    const modal = document.getElementById('authModal');
    if (!modal || modal.classList.contains('hidden') || modal.classList.contains('auth-closing')) return;
    const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      modal.classList.add('hidden');
      return;
    }
    // Play the exit animation, then hide once it has finished.
    modal.classList.add('auth-closing');
    clearTimeout(this._closeTimer);
    this._closeTimer = setTimeout(() => {
      modal.classList.add('hidden');
      modal.classList.remove('auth-closing');
    }, 220);
  },

  // Gentle horizontal shake used when validation or a request fails.
  _shake(formId) {
    const form = document.getElementById(formId);
    if (!form || typeof form.animate !== 'function') return;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    form.animate(
      [
        { transform: 'translateX(0)' },
        { transform: 'translateX(-6px)' },
        { transform: 'translateX(5px)' },
        { transform: 'translateX(-3px)' },
        { transform: 'translateX(0)' },
      ],
      { duration: 340, easing: 'cubic-bezier(0.36, 0.07, 0.19, 0.97)' }
    );
  },

  hasGuestSession() {
    try { return sessionStorage.getItem(this._guestKey) === 'active'; }
    catch (_) { return false; }
  },

  continueAsGuest() {
    try { sessionStorage.setItem(this._guestKey, 'active'); } catch (_) {}
    this._enterApp('guest');
  },

  showGateway() {
    document.body.classList.add('auth-gated');
    const gateway = document.getElementById('authGateway');
    if (gateway) gateway.hidden = false;
  },

  _enterApp(mode) {
    if (mode === 'account') {
      try { sessionStorage.removeItem(this._guestKey); } catch (_) {}
    }
    document.body.classList.remove('auth-gated');
    const gateway = document.getElementById('authGateway');
    if (gateway) gateway.hidden = true;
    if (window.App) {
      if (!App._initialized) App.init();
      else if (App.onAuthChanged) App.onAuthChanged(mode);
    }
  },

  setTab(tab) {
    if (tab === 'forgot' || tab === 'reset') this.setMode(tab);
    else this.setMode(tab === 'register' ? 'register' : 'login');
  },

  setMode(mode) {
    const forms = {
      login: 'authLoginForm',
      register: 'authRegisterForm',
      forgot: 'authForgotForm',
      reset: 'authResetForm',
    };
    Object.entries(forms).forEach(([name, id]) => {
      const form = document.getElementById(id);
      if (form) form.classList.toggle('hidden', name !== mode);
    });
    const tabs = document.querySelector('.auth-tabs');
    if (tabs) tabs.classList.toggle('hidden', mode === 'forgot' || mode === 'reset');
    document.querySelectorAll('[data-auth-tab]').forEach(btn => {
      const active = btn.dataset.authTab === mode;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', String(active));
    });
    const copy = {
      login: ['Welcome back', 'Sign in to keep your watchlist and taste profile across devices.'],
      register: ['Create your account', 'Keep your watchlist, likes and insights private to your account.'],
      forgot: ['Reset your password', 'We will email you a secure link that expires in one hour.'],
      reset: ['Choose a new password', 'Your reset link is valid for one hour and signs out all devices.'],
    };
    const [titleText, subtitleText] = copy[mode] || copy.login;
    const title = document.getElementById('authModalTitle');
    const subtitle = document.getElementById('authSubtitle');
    if (title) title.textContent = titleText;
    if (subtitle) subtitle.textContent = subtitleText;
  },

  async login() {
    if (this._busy) return;
    const email = (document.getElementById('authLoginEmail') || {}).value || '';
    const password = (document.getElementById('authLoginPassword') || {}).value || '';
    if (!email.trim() || !password) {
      Notifications.show('Enter your email and password.', 'info');
      this._shake('authLoginForm');
      return;
    }
    this._busy = true;
    try {
      const data = await API.login(email.trim(), password);
      this._apply(data);
      this.close();
      this._enterApp('account');
      Notifications.show(`Welcome back, ${data.user.username}.`, 'success');
    } catch (err) {
      Notifications.show(err.message || 'Sign in failed.', 'error');
      this._shake('authLoginForm');
    } finally {
      this._busy = false;
    }
  },

  async register() {
    if (this._busy) return;
    const username = (document.getElementById('authRegisterUsername') || {}).value || '';
    const email = (document.getElementById('authRegisterEmail') || {}).value || '';
    const password = (document.getElementById('authRegisterPassword') || {}).value || '';

    const cleanName = username.trim();
    if (cleanName.length < 3 || cleanName.length > 50) {
      Notifications.show('Username must be 3–50 characters.', 'info');
      this._shake('authRegisterForm');
      return;
    }
    if (password.length < 8 || password.length > 128 ||
        !/[A-Za-z]/.test(password) || !/[0-9]/.test(password)) {
      Notifications.show('Password must be 8–128 characters with a letter and a digit.', 'info');
      this._shake('authRegisterForm');
      return;
    }
    this._busy = true;
    try {
      const data = await API.register(email.trim(), cleanName, password);
      this._apply(data);
      this.close();
      this._enterApp('account');
      if (data && data.verification_sent) {
        Notifications.show('Account created. Check your inbox to verify your email.', 'success');
      } else {
        Notifications.show('Account created. Email delivery is not configured, so the verification link is in the server log.', 'success');
      }
    } catch (err) {
      Notifications.show(err.message || 'Registration failed.', 'error');
      this._shake('authRegisterForm');
    } finally {
      this._busy = false;
    }
  },

  async requestReset() {
    if (this._busy) return;
    const email = (document.getElementById('authForgotEmail') || {}).value || '';
    if (!email.trim()) {
      Notifications.show('Enter your account email.', 'info');
      this._shake('authForgotForm');
      return;
    }
    this._busy = true;
    try {
      await API.requestPasswordReset(email.trim());
      Notifications.show('If that email is registered, a reset link is on its way.', 'success');
      this.setMode('login');
    } catch (err) {
      Notifications.show(err.message || 'The reset email could not be sent.', 'error');
      this._shake('authForgotForm');
    } finally {
      this._busy = false;
    }
  },

  async resetPassword() {
    if (this._busy) return;
    const token = (document.getElementById('authResetToken') || {}).value || '';
    const password = (document.getElementById('authResetPassword') || {}).value || '';
    const confirm = (document.getElementById('authResetConfirm') || {}).value || '';
    if (!token) {
      Notifications.show('Open the reset link from your email first.', 'error');
      return;
    }
    if (password !== confirm) {
      Notifications.show('New password and confirmation do not match.', 'info');
      this._shake('authResetForm');
      return;
    }
    this._busy = true;
    try {
      await API.confirmPasswordReset(token, password, confirm);
      this._clear();
      const tokenInput = document.getElementById('authResetToken');
      const passwordInput = document.getElementById('authResetPassword');
      const confirmInput = document.getElementById('authResetConfirm');
      [tokenInput, passwordInput, confirmInput].forEach(el => { if (el) el.value = ''; });
      this.setMode('login');
      Notifications.show('Password updated. Sign in with your new password.', 'success');
    } catch (err) {
      Notifications.show(err.message || 'The password could not be reset.', 'error');
      this._shake('authResetForm');
    } finally {
      this._busy = false;
    }
  },

  async _handleUrlTokens() {
    let params;
    try { params = new URLSearchParams(window.location.search); } catch (_) { return; }
    const verify = params.get('verify');
    const reset = params.get('reset');
    if (!verify && !reset) return;

    // Remove the one-time token from the address bar before doing anything.
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, '', window.location.pathname + window.location.hash);
    }

    if (reset) {
      const tokenInput = document.getElementById('authResetToken');
      if (tokenInput) tokenInput.value = reset;
      this.open('reset');
      return;
    }

    try {
      await API.confirmEmail(verify);
      Notifications.show('Email verified. Thanks!', 'success');
      try {
        const data = await API.authMe();
        this._apply(data);
      } catch (_) {}
    } catch (err) {
      Notifications.show(err.message || 'This verification link is invalid or has expired.', 'error');
    }
  },

  async logout() {
    if (this._busy) return;
    this._busy = true;
    try {
      await API.logout();
    } catch (err) {
      Notifications.show(err.message || 'Sign out failed. Please try again.', 'error');
      this._busy = false;
      return;
    }
    this._clear();
    try { sessionStorage.removeItem(this._guestKey); } catch (_) {}
    this._busy = false;
    this.close();
    this.showGateway();
    Notifications.show('Signed out.', 'success');
  },

  _apply(data) {
    this.user = (data && data.user) || null;
    this.csrfToken = (data && data.csrf_token) || '';
    this._render();
  },

  _clear() {
    this.user = null;
    this.csrfToken = '';
    this._render();
  },

  _render() {
    const signIn = document.getElementById('authSignInBtn');
    const chip = document.getElementById('authUserChip');
    const name = document.getElementById('authUsername');
    const avatar = document.getElementById('profileAvatarChip');
    const dropdown = document.getElementById('profileDropdown');
    const menuButton = document.getElementById('profileMenuBtn');
    const avatars = { film: '🎬', star: '⭐', moon: '🌙', comet: '☄️', heart: '💜', popcorn: '🍿' };
    if (signIn) signIn.classList.toggle('hidden', !!this.user);
    if (chip) chip.classList.toggle('hidden', !this.user);
    if (name) name.textContent = this.user ? this.user.username : '';
    if (avatar) avatar.textContent = this.user ? (avatars[this.user.avatar_key] || avatars.film) : avatars.film;
    if (dropdown) dropdown.classList.add('hidden');
    if (menuButton) menuButton.setAttribute('aria-expanded', 'false');
  },
};
