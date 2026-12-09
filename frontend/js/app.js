/* ============================================================
   CineMind — Main Application Logic (Premium UI)
   ============================================================ */

document.addEventListener('DOMContentLoaded', () => {
  Auth.init().then(user => {
    if (user) Auth._enterApp('account');
    else if (Auth.hasGuestSession()) Auth._enterApp('guest');
    else Auth.showGateway();
  }).catch(() => Auth.showGateway());
});

const App = window.App = {
  init() {
    if (this._initialized) return;
    this._initialized = true;
    this.searchInput   = document.getElementById('searchInput');
    this.searchBtn     = document.getElementById('searchBtn');
    this.chatToggleBtn = document.getElementById('chatToggleBtn');
    this.loadingBar    = document.getElementById('loadingBar');
    this.loadingText   = document.getElementById('loadingText');
    this.errorBox      = document.getElementById('errorBox');
    this.selectedSec   = document.getElementById('selectedSection');
    this.searchSec     = document.getElementById('searchResultsSection');
    this.recSec        = document.getElementById('recommendationsSection');
    this.welcomeSec    = document.getElementById('welcomeSection');
    this.searchResults = document.getElementById('searchResults');
    this.recsContainer = document.getElementById('recommendations');
    this.recCount      = document.getElementById('recCount');
    this.backHomeFab = document.getElementById('backHomeFab');
    this.footerTopBtn = document.getElementById('footerTopBtn');
    // selected / hero
    this.heroBackdrop = document.getElementById('heroBackdrop');
    this.selPoster  = document.getElementById('selectedPoster');
    this.selTitle   = document.getElementById('selectedTitle');
    this.selOver    = document.getElementById('selectedOverview');
    this.selMeta    = document.getElementById('selectedMeta');
    // modal
    this.modal       = document.getElementById('movieModal');
    this.modalClose  = document.getElementById('modalClose');
    this.modalPoster = document.getElementById('modalPoster');
    this.modalTitle  = document.getElementById('modalTitle');
    this.modalOver   = document.getElementById('modalOverview');
    this.modalMeta   = document.getElementById('modalMeta');
    // chat
    this.chatPanel    = document.getElementById('chatPanel');
    this.chatLauncher = document.getElementById('chatLauncher');
    this.chatBackdrop = document.getElementById('chatBackdrop');
    this.chatCloseBtn = document.getElementById('chatCloseBtn');
    this.chatMessages = document.getElementById('chatMessages');
    this.chatForm     = document.getElementById('chatForm');
    this.chatInput    = document.getElementById('chatInput');
    this.chatPersonalizeToggle = document.getElementById('chatPersonalizeToggle');
    this.chatHistory = [];
    this.chatExcludeTitles = [];
    this.chatLastRecommendations = [];
    this.chatPersonalized = true;
    try {
      this.chatPersonalized = localStorage.getItem('cinemind.chatPersonalized') !== 'off';
    } catch (e) {}
    if (this.chatPersonalizeToggle) {
      this.chatPersonalizeToggle.checked = this.chatPersonalized;
      this.chatPersonalizeToggle.setAttribute('aria-checked', String(this.chatPersonalized));
    }
    this.heroExploreBtn = document.getElementById('heroExploreBtn');
    this.heroAIBtn      = document.getElementById('heroAIBtn');
    // recommendation lab (RecLab)
    this.recLab          = document.getElementById('recLab');
    this.recLabNavBtn    = document.getElementById('recLabNavBtn');
    this.recLabWsTitle   = document.getElementById('recLabWsTitle');
    this.recLabWorkspace = document.getElementById('recLabWorkspace');
    this.recLabTab       = null;
    this.recLabActive    = false;
    this._reclabMeta = {
      discovery:   { title: 'AI Discovery' },
      whatif:      { title: 'What-If' },
      watchlist:   { title: 'My Watchlist' },
      preferences: { title: 'My Preferences' },
      insights:    { title: 'Recommendation Insights' },
      history:     { title: 'Recommendation History' },
    };
    // feature tool modal
    this.featureModal      = document.getElementById('featureModal');
    this.featureModalClose = document.getElementById('featureModalClose');
    this.featureModalTitle = document.getElementById('featureModalTitle');
    this.featureModalBody  = document.getElementById('featureModalBody');
    this.featureBackdrop   = this.featureModal ? this.featureModal.querySelector('.modal-backdrop') : null;
    // movie modal action bar
    this.modalWatchlistBtn = document.getElementById('modalWatchlistBtn');
    this.modalLikeBtn      = document.getElementById('modalLikeBtn');
    this.modalDislikeBtn   = document.getElementById('modalDislikeBtn');
    this.modalCompareBtn   = document.getElementById('modalCompareBtn');
    this.modalMoreBtn      = document.getElementById('modalTargetBtn');
    this.modalReasonsBox   = document.getElementById('modalReasons');
    // compare dock
    this.compareDock     = document.getElementById('compareDock');
    this.compareChips    = document.getElementById('compareChips');
    this.compareActionBtn = document.getElementById('compareActionBtn');
    this.compareClearBtn = document.getElementById('compareClearBtn');

    this.modalId = null;
    this.modalMovieTitle = null;
    this.compareList = [];
    this._reasonsCache = {};

    this._bindEvents();
    this._applyAuthState();
    this._welcomeChat();
    this._loadStats();       // hero stat numbers come from /api
    this._loadHomeRows();   // fetch trending + top-rated on page load
  },

  _applyAuthState() {
    const signedIn = !!(window.Auth && Auth.user);
    const toggle = this.chatPersonalizeToggle;
    if (!signedIn) {
      this.chatPersonalized = false;
      if (toggle) {
        toggle.checked = false;
        toggle.disabled = true;
        toggle.setAttribute('aria-checked', 'false');
        toggle.title = 'Sign in to personalize chat with your taste profile';
      }
      return;
    }

    let stored = true;
    try {
      stored = localStorage.getItem('cinemind.chatPersonalized') !== 'off';
    } catch (e) {}
    this.chatPersonalized = stored;
    if (toggle) {
      toggle.disabled = false;
      toggle.checked = stored;
      toggle.setAttribute('aria-checked', String(stored));
      toggle.title = 'Use your likes and dislikes to rank chat results';
    }
  },

  onAuthChanged(reason) {
    this._applyAuthState();
    if (reason === 'expired') {
      this.chatHistory = [];
      this.chatExcludeTitles = [];
      return;
    }
    this._loadForYouRow();
    this._loadRecentlyViewedRow();
    if (reason === 'init') return;

    this.chatHistory = [];
    this.chatExcludeTitles = [];

    if (this.recLabActive && ['watchlist', 'preferences', 'insights', 'history'].includes(this.recLabTab)) {
      this.switchRecLabTab(this.recLabTab);
    }
    if (this.modalId && this.modal && !this.modal.classList.contains('hidden')) {
      API.watchlistCheck(this.modalId)
        .then(r => this._setWatchlistBtn(!!r.in_watchlist))
        .catch(() => {});
    }
  },

  _bindEvents() {
    this.searchBtn.addEventListener('click', () => this.doSearch());
    this.searchInput.addEventListener('keydown', e => {
      if (e.key === 'Enter') this.doSearch();
    });
    if (this.heroExploreBtn) {
      this.heroExploreBtn.addEventListener('click', () => {
        const target = document.getElementById('carouselSection');
        if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
    }
    if (this.heroAIBtn) {
      this.heroAIBtn.addEventListener('click', () => this._toggleChat(true));
    }
    document.querySelectorAll('.chip[data-search]').forEach(chip => {
      chip.addEventListener('click', () => {
        this.searchInput.value = chip.dataset.search;
        this.doSearch();
      });
    });
    this.modalClose.addEventListener('click', () => this._closeModal());
    this.modal.querySelector('.modal-backdrop').addEventListener('click', () => this._closeModal());
    document.querySelectorAll('.btn-back').forEach(btn => {
      btn.addEventListener('click', () => this._backHome());
    });
    if (this.backHomeFab) {
      this.backHomeFab.addEventListener('click', () => this._backHome());
    }
    if (this.footerTopBtn) {
      this.footerTopBtn.addEventListener('click', () => window.scrollTo({ top: 0, behavior: 'smooth' }));
    }
    document.querySelectorAll('[data-footer-home]').forEach(link => {
      link.addEventListener('click', e => { e.preventDefault(); this._backHome(); });
    });
    document.querySelectorAll('[data-lab-tab]').forEach(link => {
      link.addEventListener('click', e => { e.preventDefault(); this.openRecLabTab(link.dataset.labTab); });
    });
    document.querySelectorAll('[data-genre]').forEach(link => {
      link.addEventListener('click', e => { e.preventDefault(); this.exploreGenre(link.dataset.genre); });
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') {
        if (this.chatPanel.classList.contains('open')) this._toggleChat(false);
        else if (!this.modal.classList.contains('hidden')) this._closeModal();
        else if (this.featureModal && !this.featureModal.classList.contains('hidden')) this._closeFeature();
        else if (this.recLabActive) this._backHome();
      }
    });
    // recommendation lab (RecLab) navigation + sub-tabs
    if (this.recLabNavBtn) this.recLabNavBtn.addEventListener('click', () => this.openRecLab());
    document.querySelectorAll('[data-browse-catalogue], #browseCatalogueBtn').forEach(el => {
      el.addEventListener('click', e => { e.preventDefault(); this.openBrowse(); });
    });
    document.querySelectorAll('.reclab-tab').forEach(btn => {
      btn.addEventListener('click', () => this.switchRecLabTab(btn.dataset.tab));
    });
    // feature modal open/close
    if (this.featureModalClose) this.featureModalClose.addEventListener('click', () => this._closeFeature());
    if (this.featureBackdrop) this.featureBackdrop.addEventListener('click', () => this._closeFeature());
    // movie modal actions
    if (this.modalWatchlistBtn) this.modalWatchlistBtn.addEventListener('click', () => this.toggleWatchlist());
    if (this.modalLikeBtn) this.modalLikeBtn.addEventListener('click', () => this.sendFeedback('like'));
    if (this.modalDislikeBtn) this.modalDislikeBtn.addEventListener('click', () => this.sendFeedback('dislike'));
    if (this.modalCompareBtn) this.modalCompareBtn.addEventListener('click', () => {
      if (!this.modalId) return;
      this.addToCompare(this.modalId, this.modalMovieTitle);
      this._setModalCompareAdded();
    });
    if (this.modalMoreBtn) this.modalMoreBtn.addEventListener('click', () => {
      const t = this.modalMovieTitle;
      if (!t) return;
      this._closeModal();
      this._closeFeature();
      this.showMovieAndRecommend(t);
    });
    // compare dock
    if (this.compareActionBtn) this.compareActionBtn.addEventListener('click', () => this.openCompare());
    if (this.compareClearBtn) this.compareClearBtn.addEventListener('click', () => {
      this.compareList = [];
      this._renderCompareDock();
    });
    this.chatToggleBtn.addEventListener('click', () => this._toggleChat(true));
    this.chatLauncher.addEventListener('click', () => {
      // toggle on/off when clicking the floating button
      if (this.chatPanel.classList.contains('open')) this._toggleChat(false);
      else this._toggleChat(true);
    });
    this.chatBackdrop.addEventListener('click', () => this._toggleChat(false));
    this.chatCloseBtn.addEventListener('click', () => this._toggleChat(false));
    if (this.chatPersonalizeToggle) {
      this.chatPersonalizeToggle.addEventListener('change', () => {
        this.chatPersonalized = this.chatPersonalizeToggle.checked;
        this.chatPersonalizeToggle.setAttribute('aria-checked', String(this.chatPersonalized));
        try {
          localStorage.setItem('cinemind.chatPersonalized', this.chatPersonalized ? 'on' : 'off');
        } catch (e) {}
      });
    }
    // quick reply chips
    document.querySelectorAll('.quick-reply').forEach(chip => {
      chip.addEventListener('click', () => {
        this.chatInput.value = chip.dataset.msg;
        this.sendChat();
      });
    });
    this.chatForm.addEventListener('submit', e => {
      e.preventDefault();
      this.sendChat();
    });
    if (this.chatInput) {
      this.chatInput.addEventListener('focus', () => {
        setTimeout(() => {
          if (this.chatMessages) this.chatMessages.scrollTop = this.chatMessages.scrollHeight;
        }, 180);
      });
    }
    if (window.visualViewport && this.chatPanel) {
      const inner = this.chatPanel.querySelector('.chat-panel-inner');
      const syncViewport = () => {
        if (!inner) return;
        if (!this.chatPanel.classList.contains('open') || window.innerWidth > 600) {
          inner.style.height = '';
          return;
        }
        inner.style.height = `${Math.round(window.visualViewport.height)}px`;
        if (this.chatMessages) this.chatMessages.scrollTop = this.chatMessages.scrollHeight;
      };
      window.visualViewport.addEventListener('resize', syncViewport, { passive: true });
      this._syncChatViewport = syncViewport;
    }
    document.body.addEventListener('click', e => {
      // Why Recommended toggle (inside rec cards)
      const why = e.target.closest('.rec-why-toggle');
      if (why) {
        const body = why.closest('.rec-why').querySelector('.rec-why-body');
        if (body) body.classList.toggle('open');
        why.classList.toggle('open');
        return;
      }
      // remove a chip from the compare tray
      const cx = e.target.closest('[data-compare-remove]');
      if (cx) {
        this._removeCompare(cx.dataset.compareRemove);
        return;
      }
      const card = e.target.closest('[data-movie-id]');
      if (card) {
        if (card.hasAttribute('data-search-title')) {
          this.showMovieAndRecommend(card.dataset.searchTitle);
        } else {
          this.openMovieDetails(card.dataset.movieId, {
            reasons: this._reasonsCache[card.dataset.movieId]
          });
        }
      }
    });
  },

  _showLoading(text = 'Loading…') {
    this.loadingText.textContent = text;
    this.loadingBar.classList.remove('hidden');
  },
  _hideLoading() { this.loadingBar.classList.add('hidden'); },

  _showError(msg) {
    this.errorBox.textContent = msg;
    this.errorBox.classList.remove('hidden');
    setTimeout(() => this.errorBox.classList.add('hidden'), 5000);
  },

  _hideSections() {
    this.selectedSec.classList.add('hidden');
    this.searchSec.classList.add('hidden');
    this.recSec.classList.add('hidden');
    this.welcomeSec.classList.add('hidden');
  },

  // Show/hide the home content (brand hero, carousel, rows) so search
  // results take over the top of the page like a featured stage.
  _toggleHome(show) {
    [
      'brandHeroSection', 'carouselSection', 'trendingSection', 'topRatedSection',
      'newReleasesSection', 'gemsSection', 'worldSection', 'favoritesSection',
      'forYouSection', 'recentlyViewedSection', 'genreRowsContainer',
    ].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.classList.toggle('hidden', !show);
    });
    if (this.backHomeFab) this.backHomeFab.classList.toggle('hidden', show);
  },

  // Back to the home screen (hide results + show home content)
  _backHome() {
    this._hideSections();
    this._closeRecLab();
    this.searchResults.innerHTML = '';
    this.recsContainer.innerHTML = '';
    this._hideLoading();
    this._toggleHome(true);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  },

  // ---------- Recommendation Lab (RecLab) ----------
  _toolBody() { return this.recLabWorkspace; },

  openRecLab() {
    if (this.recLabActive) { this._backHome(); return; }
    this.openRecLabTab(this.recLabTab || 'discovery');
  },

  openRecLabTab(tabKey) {
    if (!this.recLabActive) {
      if (this.featureModal && !this.featureModal.classList.contains('hidden')) this._closeFeature();
      this._hideSections();
      this._toggleHome(false);
      this.recLab.classList.remove('hidden');
      if (this.recLabNavBtn) this.recLabNavBtn.classList.add('active');
      this.recLabActive = true;
    }
    this.switchRecLabTab(tabKey);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  },

  _closeRecLab() {
    if (!this.recLabActive) return;
    this.recLab.classList.add('hidden');
    if (this.recLabNavBtn) this.recLabNavBtn.classList.remove('active');
    this.recLabActive = false;
    if (this.recLabWorkspace) this.recLabWorkspace.innerHTML = '';
  },

  // Seamless sub-tab switching — only the workspace re-renders, no page reload.
  switchRecLabTab(tabKey) {
    const meta = this._reclabMeta[tabKey];
    if (meta && this.recLabWsTitle) this.recLabWsTitle.textContent = meta.title;
    document.querySelectorAll('.reclab-tab').forEach(btn =>
      btn.classList.toggle('active', btn.dataset.tab === tabKey)
    );
    this.recLabTab = tabKey;
    const renderers = {
      discovery: 'openDiscovery',
      whatif: 'openWhatIf',
      watchlist: 'openWatchlist',
      preferences: 'openPreferences',
      insights: 'openInsights',
      history: 'openHistory',
    };
    const fn = renderers[tabKey];
    if (fn && typeof this[fn] === 'function') this[fn]();
  },

  // ---------- Search ----------
  async doSearch() {
    this._closeRecLab();
    const q = this.searchInput.value.trim();
    if (!q) {
      Notifications.show('Please type a movie title.', 'info');
      return;
    }
    this._showLoading('Searching for "' + q + '"…');
    this._hideSections();
    try {
      const data = await API.search(q);
      this._hideLoading();
      if (!data.results || data.results.length === 0) {
        this._toggleHome(true);
        this.welcomeSec.classList.remove('hidden');
        Notifications.show('No matches for "' + q + '".', 'info');
        return;
      }
      if (data.results.length === 1) {
        this.showMovieAndRecommend(data.results[0].Title);
        return;
      }
      this._toggleHome(false);
      this._renderSearchResults(data.results);
    } catch (err) {
      this._hideLoading();
      this._toggleHome(true);
      this.welcomeSec.classList.remove('hidden');
      this._showError(err.message);
    }
  },

  _renderSearchResults(movies, heading) {
    const headingEl = this.searchSec.querySelector('.section-title .title-glow');
    if (headingEl) headingEl.textContent = heading || 'Search Results';
    this._hideSections();
    this.searchSec.classList.remove('hidden');
    this.searchResults.innerHTML = movies.map(m => this._movieCardHTML(m, false, true)).join('');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  },

  // Explore a genre from the footer without touching the search box.
  async exploreGenre(genre) {
    this._closeRecLab();
    this._showLoading('Exploring ' + genre + ' movies…');
    this._hideSections();
    try {
      const data = await API.movies(60, 'popularity', { genre, minVotes: 100 });
      this._hideLoading();
      const results = data.results || [];
      if (!results.length) {
        this._toggleHome(true);
        this.welcomeSec.classList.remove('hidden');
        Notifications.show('No ' + genre + ' movies found.', 'info');
        return;
      }
      this._toggleHome(false);
      this._renderSearchResults(results, genre + ' Movies');
    } catch (err) {
      this._hideLoading();
      this._toggleHome(true);
      this.welcomeSec.classList.remove('hidden');
      this._showError(err.message);
    }
  },

  // ---------- Show a movie + its recommendations ----------
  async showMovieAndRecommend(title) {
    this._closeRecLab();
    this._showLoading('Finding recommendations for "' + title + '"…');
    this._hideSections();
    try {
      const data = await API.recommend(title, 8, !!Auth.user);
      this._hideLoading();
      this._renderSelected(data.selected_movie);
      this._renderRecommendations(data.recommendations);
      this._toggleHome(false);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err) {
      this._hideLoading();
      this._toggleHome(true);
      this.welcomeSec.classList.remove('hidden');
      this._showError(err.message);
    }
  },

  _renderSelected(movie) {
    if (!movie) return;
    this._hideSections();
    this.selectedSec.classList.remove('hidden');
    this.recSec.classList.remove('hidden');

    const poster = Utils.poster(movie.Poster_Url) || Utils.placeholder(movie.Title);

    // Hero backdrop: use poster as blurred background
    if (this.heroBackdrop && poster) {
      this.heroBackdrop.style.backgroundImage = `url("${poster}")`;
    }

    this.selPoster.src = poster;
    this.selPoster.onerror = () => { this.selPoster.src = Utils.placeholder(movie.Title); };
    this.selTitle.textContent = movie.Title;
    this.selOver.textContent = movie.Overview || 'No overview available.';

    const genres = Utils.genres(movie.Genre);
    this.selMeta.innerHTML =
      `<span class="badge rating">★ ${Utils.rating(movie.Vote_Average)}</span>` +
      `<span class="badge">${Utils.year(movie.Release_Date)}</span>` +
      genres.map(g => `<span class="badge">${Utils.esc(g)}</span>`).join('') +
      `<span class="badge">${movie.Vote_Count || 0} votes</span>`;
  },

  _renderRecommendations(movies) {
    if (!movies || movies.length === 0) {
      this.recCount.textContent = '(none)';
      this.recsContainer.innerHTML = '<p class="empty-note">No similar movies found.</p>';
      return;
    }
    this.recCount.textContent = '(' + movies.length + ')';
    this._reasonsCache = {};
    movies.forEach(m => { if (m && m.Reasons) this._reasonsCache[m.movie_id] = m.Reasons; });
    this.recsContainer.innerHTML = movies.map((m, i) => this._recCardHTML(m, i + 1)).join('');
  },

  // "Why Recommended" block — deterministic reasons from the local engine
  _whyBlock(movie) {
    const r = movie && movie.Reasons;
    if (!r || !r.reasons || r.reasons.length === 0) return '';
    return `
      <div class="rec-why">
        <button type="button" class="rec-why-toggle">Why recommended?</button>
        <div class="rec-why-body">
          ${r.reasons.slice(0, 5).map(x => `<span>${Utils.esc(x)}</span>`).join('')}
        </div>
      </div>`;
  },

  _recCardHTML(movie, rank) {
    const poster = Utils.poster(movie.Poster_Url) || Utils.placeholder(movie.Title);
    const ph = Utils.placeholder(movie.Title).replace(/'/g, "\\'");
    const sim = movie.Semantic_Similarity || 0;
    const simPct = Utils.simPercent(sim);
    const width = Math.max(0, Math.min(100, Math.round(sim * 100)));
    const genres = Utils.genres(movie.Genre);
    const top = rank === 1;
    const why = this._whyBlock(movie);
    const topBadge = top
      ? `<span class="top-badge">
           <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><path d="m5 12 5 5L20 7"/></svg>
           TOP MATCH</span>`
      : '';
    return `
      <div class="rec-card${top ? ' top' : ''}" data-movie-id="${movie.movie_id}">
        <div class="rec-poster-wrap">
          <span class="rec-rank">${rank}</span>
          <img src="${poster}" alt="${Utils.esc(movie.Title)}" onerror="this.src='${ph}'" />
          <div class="rec-open">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8Z"/><circle cx="12" cy="12" r="3"/>
            </svg>
          </div>
        </div>
        <div class="rec-info">
          ${topBadge}
          <div class="rec-title">${Utils.esc(movie.Title)}</div>
          <div class="rec-meta">
            <span class="star">★</span> ${Utils.rating(movie.Vote_Average)}
            <span>·</span> ${Utils.year(movie.Release_Date)}
            <span>·</span> <span class="rec-genre">${Utils.esc(genres[0] || 'Film')}</span>
          </div>
          <div class="rec-match">
            <div class="match-top">
              <span class="match-label">Semantic match</span>
              <span class="match-value">${simPct}</span>
            </div>
            <div class="match-bar"><span class="match-fill" style="width:${width}%"></span></div>
          </div>
          ${why}
        </div>
      </div>`;
  },

  _movieCardHTML(movie, showSim, searchResult) {
    const poster = Utils.poster(movie.Poster_Url) || Utils.placeholder(movie.Title);
    const genres = Utils.genres(movie.Genre);
    const sim = showSim ? `<span class="sim-badge">${Utils.simPercent(movie.Semantic_Similarity)}</span>` : '';
    const ph = Utils.placeholder(movie.Title).replace(/'/g, "\\'");
    const searchAttr = searchResult ? ` data-search-title="${Utils.esc(movie.Title)}"` : '';
    return `
      <div class="movie-card small" data-movie-id="${movie.movie_id}"${searchAttr}>
        <div class="poster-wrap">
          <img src="${poster}" alt="${Utils.esc(movie.Title)}"
               onerror="this.src='${ph}'" />
          ${sim}
        </div>
        <div class="card-body">
          <div class="card-title">${Utils.esc(movie.Title)}</div>
          <div class="card-meta">
            <span class="star">★</span> ${Utils.rating(movie.Vote_Average)}
            <span>·</span>
            <span>${Utils.year(movie.Release_Date)}</span>
            <span>·</span>
            <span>${Utils.esc(genres[0] || 'Film')}</span>
          </div>
        </div>
      </div>`;
  },

  // ---------- Movie details modal ----------
  async openMovieDetails(movieId, extra) {
    if (this.featureModal && !this.featureModal.classList.contains('hidden')) this._closeFeature();
    this._showLoading('Loading movie details…');
    try {
      const movie = await API.movieDetails(movieId);
      this._hideLoading();
      this._renderModal(movie, extra);
      this._loadRecentlyViewedRow();
    } catch (err) {
      this._hideLoading();
      this._showError(err.message);
    }
  },

  _renderModal(movie, extra) {
    const poster = Utils.poster(movie.Poster_Url) || Utils.placeholder(movie.Title);
    this.modalPoster.src = poster;
    this.modalPoster.onerror = () => { this.modalPoster.src = Utils.placeholder(movie.Title); };
    this.modalTitle.textContent = movie.Title;
    this.modalOver.textContent = movie.Overview || 'No overview available.';

    this.modalId = String(movie.movie_id);
    this.modalMovieTitle = movie.Title;

    const genres = Utils.genres(movie.Genre);
    this.modalMeta.innerHTML = `
      <div class="meta-item"><label>Rating</label><span>★ ${Utils.rating(movie.Vote_Average)} (${movie.Vote_Count || 0} votes)</span></div>
      <div class="meta-item"><label>Release Date</label><span>${Utils.esc(movie.Release_Date || 'N/A')}</span></div>
      <div class="meta-item"><label>Genres</label><span>${genres.map(g=>Utils.esc(g)).join(', ') || 'N/A'}</span></div>
      <div class="meta-item"><label>Language</label><span>${Utils.esc(movie.Original_Language || 'N/A')}</span></div>
      <div class="meta-item"><label>Popularity</label><span>${Utils.esc(movie.Popularity || 'N/A')}</span></div>
      <div class="meta-item"><label>Movie ID</label><span>${Utils.esc(movie.movie_id)}</span></div>`;

    // Why Recommended block (shown when this movie came from a recommendation)
    const reasons = (extra && extra.reasons) || movie.Reasons;
    if (this.modalReasonsBox) {
      if (reasons && reasons.reasons && reasons.reasons.length) {
        this.modalReasonsBox.classList.remove('hidden');
        this.modalReasonsBox.innerHTML =
          `<div class="why-kicker">
             <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/></svg>
             WHY RECOMMENDED
           </div>
           <ul class="why-list">${reasons.reasons.map(r => `<li>${Utils.esc(r)}</li>`).join('')}</ul>` +
          (reasons.factors && reasons.factors.semantic != null
            ? `<div class="why-sem">Semantic proximity: <b>${reasons.factors.semantic}</b>${reasons.factors.genre_overlap && reasons.factors.genre_overlap.length ? ' · Shared genres: ' + Utils.esc(reasons.factors.genre_overlap.join(', ')) : ''}</div>`
            : '');
      } else {
        this.modalReasonsBox.classList.add('hidden');
        this.modalReasonsBox.innerHTML = '';
      }
    }

    // reset like/dislike + watchlist + compare button states
    this._setModalFeedback(null);
    this._setModalCompareAdded();
    this._setWatchlistBtn(false);
    this._readWatchlistState(movie.movie_id);

    this.modal.classList.remove('hidden');
  },

  _readWatchlistState(movieId) {
    API.watchlistCheck(movieId).then(s => {
      this._setWatchlistBtn(!!(s && s.in_watchlist));
    }).catch(() => {});
  },

  _setWatchlistBtn(state) {
    if (!this.modalWatchlistBtn) return;
    const span = this.modalWatchlistBtn.querySelector('span');
    this.modalWatchlistBtn.classList.toggle('on', !!state);
    if (span) span.textContent = state ? 'In Watchlist' : 'Watchlist';
  },

  _setModalFeedback(action) {
    if (this.modalLikeBtn) this.modalLikeBtn.classList.toggle('on', action === 'like');
    if (this.modalDislikeBtn) this.modalDislikeBtn.classList.toggle('on', action === 'dislike');
  },

  _setModalCompareAdded() {
    if (!this.modalCompareBtn) return;
    const inList = this.modalId && this.compareList.some(c => c.id === this.modalId);
    this.modalCompareBtn.classList.toggle('on', !!inList);
    const span = this.modalCompareBtn.querySelector('span');
    if (span) span.textContent = inList ? 'In Compare' : 'Compare';
  },

  // ---------- Movie modal actions ----------
  async toggleWatchlist() {
    if (!this.modalId) return;
    try {
      const inList = !!(await API.watchlistCheck(this.modalId)).in_watchlist;
      if (inList) {
        await API.watchlistRemove(this.modalId);
        Notifications.show('Removed from watchlist.', 'success');
        this._setWatchlistBtn(false);
      } else {
        const r = await API.watchlistAdd(this.modalId);
        Notifications.show(r.added ? 'Added to watchlist.' : 'Already in your watchlist.', 'success');
        this._setWatchlistBtn(true);
      }
    } catch (err) {
      this._showError(err.message);
    }
  },

  async sendFeedback(action) {
    if (!this.modalId) return;
    try {
      await API.feedback(this.modalId, action);
      Notifications.show(
        action === 'like'
          ? 'Liked — saved to your taste profile.'
          : 'Disliked — fewer of these in the future.',
        'success'
      );
      this._setModalFeedback(action);
    } catch (err) {
      this._showError(err.message);
    }
  },

  // ---------- Compare ----------
  addToCompare(id, title) {
    if (!id) return;
    if (this.compareList.length >= 3) {
      Notifications.show('Compare supports up to 3 movies.', 'info');
      return;
    }
    if (this.compareList.some(c => c.id === id)) {
      Notifications.show('Already in the compare tray.', 'info');
      return;
    }
    this.compareList.push({ id, title: title || 'Movie' });
    this._renderCompareDock();
    this._setModalCompareAdded();
    Notifications.show('Added to compare. Pick at least one more movie.', 'success');
  },

  _removeCompare(id) {
    this.compareList = this.compareList.filter(c => c.id !== id);
    this._renderCompareDock();
    this._setModalCompareAdded();
  },

  _renderCompareDock() {
    if (!this.compareDock) return;
    const showing = this.compareList.length > 0;
    this.compareDock.classList.toggle('hidden', !showing);
    document.body.classList.toggle('has-compare-dock', showing);
    this.compareChips.innerHTML = this.compareList.map(c =>
      `<span class="compare-chip">${Utils.esc(c.title)}
         <button class="compare-chip-x" data-compare-remove="${Utils.esc(c.id)}" aria-label="Remove">&times;</button>
       </span>`
    ).join('');
    const btn = this.compareActionBtn;
    if (btn) {
      btn.disabled = this.compareList.length < 2;
      btn.textContent = 'Compare (' + this.compareList.length + '/3)';
    }
  },

  async openCompare() {
    if (this.compareList.length < 2) {
      Notifications.show('Add at least 2 movies to compare.', 'info');
      return;
    }
    this._openFeature('Compare Movies');
    const body = this.featureModalBody;
    body.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Comparing movies…</div>';
    try {
      const data = await API.compare(this.compareList.map(c => c.id));
      const results = data.results || [];
      if (!results.length) {
        body.innerHTML = '<div class="empty-note">Nothing to compare.</div>';
        return;
      }
      const pairSim = results[0].Pair_Similarity != null;
      body.innerHTML =
        `<div class="compare-grid cols-${results.length}">` +
        results.map((m, i) => this._compareColHTML(m, i, results.length)).join('') +
        `</div>` +
        (pairSim
          ? `<div class="pair-note">Pairwise cosine similarity (same embedding space): <b>${results[0].Pair_Similarity}</b></div>`
          : '');
    } catch (err) {
      body.innerHTML = `<div class="error-box">${Utils.esc(err.message)}</div>`;
    }
  },

  _compareColHTML(movie, idx, total) {
    const poster = Utils.poster(movie.Poster_Url) || Utils.placeholder(movie.Title);
    const ph = Utils.placeholder(movie.Title).replace(/'/g, "\\'");
    const genres = Utils.genres(movie.Genre);
    const sim = (total === 2 && movie.Pair_Similarity != null)
      ? `<div class="cmp-sim">
           <span class="match-label">Pair similarity</span>
           <span class="match-value">${movie.Pair_Similarity}</span>
         </div>`
      : '';
    const scoreLabel = movie.Final_Score != null ? 'Final_Score' : (movie.Relevance != null ? 'Relevance' : null);
    return `
      <div class="compare-col" data-movie-id="${Utils.esc(movie.movie_id)}">
        <div class="compare-poster-wrap">
          <span class="compare-col-rank">${idx + 1}</span>
          <img src="${poster}" alt="${Utils.esc(movie.Title)}" onerror="this.src='${ph}'"/>
        </div>
        <h4 class="compare-title">${Utils.esc(movie.Title)}</h4>
        <div class="compare-meta">
          <span class="star">★</span> ${Utils.rating(movie.Vote_Average)}
          <span>·</span> ${Utils.year(movie.Release_Date)}
          <span>·</span> ${Utils.esc(genres.join(', ') || 'N/A')}
        </div>
        <p class="compare-overview">${Utils.esc((movie.Overview || 'No overview available.').slice(0, 240))}${(movie.Overview || '').length > 240 ? '…' : ''}</p>
        ${sim}
        <div class="compare-stats">
          <div><span class="match-label">Popularity</span><b>${Utils.esc(movie.Popularity ?? 'N/A')}</b></div>
          <div><span class="match-label">Votes</span><b>${Utils.esc(movie.Vote_Count ?? 'N/A')}</b></div>
          <div><span class="match-label">Language</span><b>${Utils.esc(movie.Original_Language ?? 'N/A')}</b></div>
          ${scoreLabel && movie[scoreLabel] != null ? `<div><span class="match-label">${scoreLabel}</span><b>${movie[scoreLabel]}</b></div>` : ''}
        </div>
      </div>`;
  },

  _closeModal() { this.modal.classList.add('hidden'); },

  // ---------- Feature tool modal ----------
  _openFeature(title) {
    this.featureModalTitle.textContent = title;
    this.featureModalBody.innerHTML = '';
    this.featureModal.classList.remove('hidden');
  },

  // Paginated catalogue browser: sort, then append batches with "Load more".
  openBrowse() {
    this._openFeature('Browse catalogue');
    const body = this.featureModalBody;
    this.browseState = { offset: 0, limit: 24, sort: 'popularity', total: 0, loading: false };
    body.innerHTML = `
      <section class="browse-screen">
        <div class="browse-controls">
          <label class="browse-sort-label">Sort by
            <select id="browseSort">
              <option value="popularity">Popularity</option>
              <option value="rating">Rating</option>
              <option value="newest">Newest</option>
              <option value="favorites">Most voted</option>
              <option value="gems">Hidden gems</option>
              <option value="title">Title A–Z</option>
            </select>
          </label>
          <span class="browse-status" id="browseCount"></span>
        </div>
        <div class="browse-grid" id="browseGrid"></div>
        <div class="browse-foot">
          <button type="button" class="btn btn-primary" id="browseMore">Load more</button>
        </div>
      </section>`;
    const sort = document.getElementById('browseSort');
    if (sort) sort.addEventListener('change', () => {
      this.browseState.sort = sort.value;
      this.browseState.offset = 0;
      this._loadBrowse(true);
    });
    const more = document.getElementById('browseMore');
    if (more) more.addEventListener('click', () => this._loadBrowse(false));
    this._loadBrowse(true);
  },

  async _loadBrowse(reset) {
    const state = this.browseState;
    const grid = document.getElementById('browseGrid');
    const more = document.getElementById('browseMore');
    const count = document.getElementById('browseCount');
    if (!state || !grid || state.loading) return;
    state.loading = true;
    if (more) { more.disabled = true; more.textContent = 'Loading…'; }
    try {
      if (reset) state.offset = 0;
      const res = await API.movies(state.limit, state.sort, { offset: state.offset });
      const movies = res.results || [];
      state.total = Number(res.total) || (state.offset + movies.length);
      if (reset) grid.innerHTML = '';
      grid.insertAdjacentHTML('beforeend', movies.map(m => {
        const poster = Utils.poster(m.Poster_Url) || Utils.placeholder(m.Title);
        const ph = Utils.placeholder(m.Title).replace(/'/g, "\\'");
        return `
          <div class="browse-card" data-movie-id="${Utils.esc(m.movie_id)}">
            <div class="poster-wrap"><img src="${poster}" alt="${Utils.esc(m.Title)}" onerror="this.src='${ph}'" /></div>
            <div class="row-card-body">
              <div class="row-card-title">${Utils.esc(m.Title)}</div>
              <div class="row-card-meta"><span class="star">★</span> ${Utils.rating(m.Vote_Average)}<span>·</span><span>${Utils.year(m.Release_Date)}</span></div>
            </div>
          </div>`;
      }).join(''));
      state.offset += movies.length;
      if (count) count.textContent = `${state.offset.toLocaleString()} of ${state.total.toLocaleString()} films`;
      if (more) {
        more.classList.toggle('hidden', !res.has_more || movies.length === 0);
        more.textContent = 'Load more';
        more.disabled = false;
      }
      if (reset && this.featureModalBody) this.featureModalBody.scrollTop = 0;
    } catch (err) {
      Notifications.show(err.message || 'The catalogue could not be loaded.', 'error');
      if (more) { more.textContent = 'Try again'; more.disabled = false; }
    } finally {
      state.loading = false;
    }
  },

  async openProfile(edit = false) {
    if (!Auth.user) {
      Auth.open('login');
      return;
    }
    this._openFeature(edit ? 'Edit profile' : 'Your profile');
    const body = this.featureModalBody;
    body.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Loading your profile…</div>';
    try {
      const profile = await API.profile();
      this.profileData = profile;
      this._renderProfile(profile, edit);
    } catch (err) {
      body.innerHTML = `<div class="error-box">${Utils.esc(err.message || 'Profile could not be loaded.')}</div>`;
    }
  },

  _renderProfile(profile, edit = false) {
    const body = this.featureModalBody;
    const avatarMap = { film: '🎬', star: '⭐', moon: '🌙', comet: '☄️', heart: '💜', popcorn: '🍿' };
    const avatarKey = profile.avatar_key || 'film';
    const avatar = avatarMap[avatarKey] || avatarMap.film;
    const date = value => value ? Utils.esc(new Date(value).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })) : 'Not available';
    const taste = profile.taste_summary || {};
    const genreItems = Array.isArray(taste.genres) ? taste.genres : [];
    const favoriteGenres = genreItems.map(item => item.name).filter(Boolean);
    const likedMovies = Array.isArray(taste.most_liked_movies) ? taste.most_liked_movies : [];
    const dislikedMovies = Array.isArray(taste.disliked_movies) ? taste.disliked_movies : [];
    const avoidedGenres = Array.isArray(taste.avoided_genres) ? taste.avoided_genres : [];
    const watchlistGenres = Array.isArray(taste.watchlist_genres) ? taste.watchlist_genres : [];
    const recent = profile.recent_recommendations || [];

    if (edit) {
      body.innerHTML = `
        <section class="profile-edit-screen">
          <button class="profile-back-link" type="button" data-profile-cancel>← Back to profile</button>
          <div class="profile-edit-heading"><span class="modal-kicker">ACCOUNT DETAILS</span><h3>Edit your profile</h3><p>Personalize how your CineMind account appears.</p></div>
          <form id="profileEditForm" class="profile-edit-form">
            <fieldset class="profile-avatar-picker"><legend>Choose an avatar</legend><div class="profile-avatar-options">
              ${Object.entries(avatarMap).map(([key, icon]) => `<button type="button" class="profile-avatar-option ${key === avatarKey ? 'selected' : ''}" data-profile-avatar="${key}" aria-label="Choose ${key} avatar" aria-pressed="${key === avatarKey}">${icon}</button>`).join('')}
            </div><input type="hidden" name="avatar_key" value="${Utils.esc(avatarKey)}" /></fieldset>
            <div class="profile-form-grid">
              <label class="auth-field"><span>Full name</span><input name="full_name" maxlength="120" value="${Utils.esc(profile.full_name || '')}" placeholder="Your name" /></label>
              <label class="auth-field"><span>Username</span><input name="username" minlength="3" maxlength="50" required value="${Utils.esc(profile.username || '')}" /></label>
            </div>
            <label class="auth-field"><span>Short bio</span><textarea name="bio" maxlength="500" rows="4" placeholder="A little about your movie taste…">${Utils.esc(profile.bio || '')}</textarea><small>Up to 500 characters.</small></label>
            <label class="auth-field profile-email-readonly"><span>Email address</span><input value="${Utils.esc(profile.email || '')}" readonly /><small>Email changes require verification and are not enabled yet.</small></label>
            <div class="profile-edit-actions"><button class="btn btn-ghost" type="button" data-profile-cancel>Cancel</button><button class="btn btn-primary" type="submit">Save profile</button></div>
          </form>
        </section>`;
      body.querySelectorAll('[data-profile-cancel]').forEach(button => button.addEventListener('click', () => this._renderProfile(profile, false)));
      const form = body.querySelector('#profileEditForm');
      body.querySelectorAll('[data-profile-avatar]').forEach(button => button.addEventListener('click', () => {
        body.querySelectorAll('[data-profile-avatar]').forEach(option => {
          const selected = option === button;
          option.classList.toggle('selected', selected);
          option.setAttribute('aria-pressed', String(selected));
        });
        form.elements.avatar_key.value = button.dataset.profileAvatar;
      }));
      form.addEventListener('submit', async event => {
        event.preventDefault();
        const submit = form.querySelector('[type="submit"]');
        submit.disabled = true;
        const payload = Object.fromEntries(new FormData(form).entries());
        try {
          const updated = await API.profileUpdate(payload);
          this.profileData = updated;
          Auth.user = { ...Auth.user, username: updated.username, full_name: updated.full_name, avatar_key: updated.avatar_key };
          Auth._render();
          Notifications.show('Profile updated.', 'success');
          this._renderProfile(updated, false);
        } catch (err) {
          Notifications.show(err.message || 'Profile could not be updated.', 'error');
          submit.disabled = false;
        }
      });
      return;
    }

    body.innerHTML = `
      <section class="profile-dashboard">
        <header class="profile-hero">
          <div class="profile-avatar-large" aria-hidden="true">${avatar}</div>
          <div class="profile-hero-copy"><span class="modal-kicker">CINEMIND PROFILE · ${Utils.esc(profile.account_type || 'Registered')}</span>
            <h3>${Utils.esc(profile.full_name || profile.username)}</h3><p>@${Utils.esc(profile.username)}</p>
          </div>
          <button class="btn btn-ghost profile-edit-button" type="button" data-profile-edit>Edit profile</button>
        </header>
        <div class="profile-stat-grid">
          <div class="profile-stat-card"><strong>${Number(profile.total_liked) || 0}</strong><span>Liked</span></div>
          <div class="profile-stat-card"><strong>${Number(profile.total_disliked) || 0}</strong><span>Disliked</span></div>
          <div class="profile-stat-card"><strong>${Number(profile.total_watchlist) || 0}</strong><span>Watchlist</span></div>
        </div>
        <div class="profile-content-grid">
          <section class="profile-panel"><span class="profile-panel-label">MOVIE TASTE</span><h4>Your favorite genres</h4>
            ${genreItems.length ? `<div class="profile-genre-distribution">${genreItems.map(item => {
              const share = Math.max(0, Math.min(100, Number(item.share) || 0));
              return `<div class="profile-genre-row"><div><span>${Utils.esc(item.name || '')}</span><small>${Number(item.count) || 0} liked ${Number(item.count) === 1 ? 'movie' : 'movies'} · ${share}%</small></div><span class="profile-genre-track"><i style="width:${share}%"></i></span></div>`;
            }).join('')}</div>` : '<p class="profile-empty">Like a few movies and your favorite genres will appear here.</p>'}
            <p class="profile-taste-copy">${Utils.esc(taste.summary || 'Your taste summary will grow as you rate movies.')}</p>
          </section>
          <section class="profile-panel"><span class="profile-panel-label">ACCOUNT</span><h4>Personal information</h4>
            <dl class="profile-details"><div><dt>Email</dt><dd>${Utils.esc(profile.email || '')} ${profile.email_verified ? '<span class="profile-verify-badge is-verified">Verified</span>' : '<span class="profile-verify-badge">Not verified</span>'}</dd></div><div><dt>Member since</dt><dd>${date(profile.created_at)}</dd></div><div><dt>Last login</dt><dd>${date(profile.last_login_at)}</dd></div></dl>
            ${profile.email_verified ? '' : '<button type="button" class="btn btn-ghost profile-verify-button" data-resend-verify>Resend verification email</button>'}
            ${profile.bio ? `<p class="profile-bio">${Utils.esc(profile.bio)}</p>` : ''}
          </section>
        </div>
        <div class="profile-content-grid profile-taste-movies-grid">
          <section class="profile-panel"><span class="profile-panel-label">YOUR LIKES</span><h4>Movies shaping your taste</h4>
            ${likedMovies.length ? `<ul class="profile-taste-movie-list">${likedMovies.map(movie => `<li><strong>${Utils.esc(movie.title || 'Untitled')}</strong><span>${Utils.esc((movie.genres || []).join(' · ') || 'Genre unavailable')}</span></li>`).join('')}</ul>` : '<p class="profile-empty">Liked movies will appear here when you rate them.</p>'}
          </section>
          <section class="profile-panel"><span class="profile-panel-label">YOUR DISLIKES</span><h4>Movies and genres to avoid</h4>
            ${dislikedMovies.length ? `<ul class="profile-taste-movie-list is-avoided">${dislikedMovies.map(movie => `<li><strong>${Utils.esc(movie.title || 'Untitled')}</strong><span>${Utils.esc((movie.genres || []).join(' · ') || 'Genre unavailable')}</span></li>`).join('')}</ul>` : '<p class="profile-empty">Disliked movies will be excluded from personalized recommendations.</p>'}
            ${avoidedGenres.length ? `<div class="profile-signal-list">${avoidedGenres.map(item => `<span class="profile-signal-chip">${Utils.esc(item.name || '')}<b>${Number(item.count) || 0}</b></span>`).join('')}</div>` : ''}
          </section>
        </div>
        <section class="profile-panel"><span class="profile-panel-label">SAVED FOR LATER</span><h4>Watchlist interests</h4>
          ${watchlistGenres.length ? `<div class="profile-genre-list">${watchlistGenres.map(item => `<span class="profile-signal-chip">${Utils.esc(item.name || '')}<b>${Number(item.count) || 0}</b></span>`).join('')}</div>` : '<p class="profile-empty">Add movies to your watchlist to see those interests here.</p>'}
          <p class="profile-taste-copy">Watchlist interests guide recommendations more lightly than movies you explicitly like.</p>
        </section>
        <section class="profile-panel profile-recent-panel"><span class="profile-panel-label">PERSONAL RECOMMENDATION INSIGHTS</span><h4>Recently recommended</h4>
          ${recent.length ? `<div class="profile-recent-list">${recent.slice(0, 8).map((title, index) => `<span><i>${String(index + 1).padStart(2, '0')}</i>${Utils.esc(title)}</span>`).join('')}</div>` : '<p class="profile-empty">Your recommendations will show up here after you explore a few movies.</p>'}
        </section>
      </section>`;
    const editButton = body.querySelector('[data-profile-edit]');
    if (editButton) editButton.addEventListener('click', () => this._renderProfile(profile, true));
    const resendButton = body.querySelector('[data-resend-verify]');
    if (resendButton) resendButton.addEventListener('click', async () => {
      resendButton.disabled = true;
      try {
        const res = await API.resendVerification();
        if (res && res.already_verified) {
          Notifications.show('Your email is already verified.', 'success');
          this.openProfile(false);
          return;
        }
        Notifications.show(
          res && res.sent
            ? 'Verification email sent.'
            : 'Email delivery is not configured; the verification link is in the server log.',
          'success'
        );
        resendButton.textContent = 'Verification email requested';
      } catch (err) {
        Notifications.show(err.message || 'Verification email could not be sent.', 'error');
        resendButton.disabled = false;
      }
    });
  },

  async openAccountSettings(tab = 'account') {
    if (!Auth.user) {
      Auth.open('login');
      return;
    }
    this._openFeature('Account settings');
    const body = this.featureModalBody;
    body.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Loading account security…</div>';
    try {
      const data = await API.sessions();
      this._renderAccountSettings(data.sessions || [], tab, !!data.truncated);
    } catch (err) {
      body.innerHTML = `<div class="error-box">${Utils.esc(err.message || 'Account settings could not be loaded.')}</div>`;
    }
  },

  _renderAccountSettings(sessions, tab = 'account', truncated = false) {
    const body = this.featureModalBody;
    const user = Auth.user || {};
    const date = value => value ? Utils.esc(new Date(value).toLocaleString()) : 'Not available';
    const sessionRows = sessions.length ? sessions.map(session => `
      <div class="security-session-row">
        <span class="security-session-icon" aria-hidden="true">${session.is_current ? '●' : '◌'}</span>
        <div class="security-session-copy"><strong>${session.is_current ? 'This device · Current session' : 'Signed-in session'}</strong><span>${Utils.esc(session.device || 'Browser session')}</span><small>Started ${date(session.created_at)} · Expires ${date(session.expires_at)}</small></div>
      </div>`).join('') : '<p class="profile-empty">No active sessions found.</p>';
    const selected = key => key === tab ? ' active' : '';

    body.innerHTML = `
      <section class="account-settings-screen">
        <header class="settings-page-heading"><span class="modal-kicker">ACCOUNT & SECURITY</span><h3>Account settings</h3><p>Manage your account details, password, and signed-in devices.</p></header>
        <div class="settings-tabs" role="tablist" aria-label="Account settings sections">
          <button type="button" role="tab" aria-selected="${tab === 'account'}" class="settings-tab${selected('account')}" data-settings-tab="account">Account</button>
          <button type="button" role="tab" aria-selected="${tab === 'security'}" class="settings-tab${selected('security')}" data-settings-tab="security">Security</button>
        </div>
        ${tab === 'account' ? `
          <section class="settings-panel">
            <span class="profile-panel-label">ACCOUNT INFORMATION</span><h4>Registered account</h4>
            <dl class="profile-details"><div><dt>Username</dt><dd>${Utils.esc(user.username || '')}</dd></div><div><dt>Email</dt><dd>${Utils.esc(user.email || '')} ${user.email_verified ? '<span class="profile-verify-badge is-verified">Verified</span>' : '<span class="profile-verify-badge">Not verified</span>'}</dd></div><div><dt>Created</dt><dd>${date(user.created_at)}</dd></div></dl>
            <p class="settings-muted">${user.email_verified ? 'Your email address is verified.' : 'Verify your email from the link we sent. You can resend it from your profile page.'} Email changes require verification and are currently read-only.</p>
            <button type="button" class="btn btn-ghost" data-settings-edit-profile>Edit profile details</button>
          </section>` : `
          <div class="security-settings-stack">
            <section class="settings-panel">
              <span class="profile-panel-label">PASSWORD</span><h4>Change password</h4>
              <p class="settings-muted">Confirm your current password. The new password must be 8–128 characters and include a letter and a number. Other sessions will be signed out.</p>
              <form id="changePasswordForm" class="security-form" autocomplete="on">
                <label class="auth-field"><span>Current password</span><input type="password" name="current_password" autocomplete="current-password" maxlength="128" required /></label>
                <div class="profile-form-grid">
                  <label class="auth-field"><span>New password</span><input type="password" name="new_password" autocomplete="new-password" minlength="8" maxlength="128" required /></label>
                  <label class="auth-field"><span>Confirm new password</span><input type="password" name="confirm_password" autocomplete="new-password" minlength="8" maxlength="128" required /></label>
                </div>
                <button class="btn btn-primary" type="submit">Update password</button>
              </form>
            </section>
            <section class="settings-panel">
              <span class="profile-panel-label">ACTIVE SESSIONS</span><h4>Signed-in devices</h4>
              <div class="security-session-list">${sessionRows}</div>
              ${truncated ? '<p class="settings-muted">Showing the 50 most recent sessions.</p>' : ''}
              <button type="button" id="logoutAllSessionsBtn" class="btn btn-ghost settings-revoke-button">Sign out all devices</button>
            </section>
            <section class="settings-panel settings-danger-panel">
              <span class="profile-panel-label">DANGER ZONE</span><h4>Delete account</h4>
              <p class="settings-muted">This permanently removes your account, watchlist, ratings, activity history, and sessions from the active CineMind database. Shared guest data and movie assets are not changed.</p>
              <form id="deleteAccountForm" class="security-form" autocomplete="off">
                <label class="auth-field"><span>Current password</span><input type="password" name="current_password" autocomplete="current-password" maxlength="128" required /></label>
                <label class="auth-field"><span>Type DELETE MY ACCOUNT to confirm</span><input type="text" name="confirmation" maxlength="32" autocomplete="off" required /></label>
                <button class="btn settings-danger-button" type="submit">Delete my account</button>
              </form>
            </section>
          </div>`}
      </section>`;

    body.querySelectorAll('[data-settings-tab]').forEach(button => button.addEventListener('click', () => {
      this._renderAccountSettings(sessions, button.dataset.settingsTab, truncated);
    }));
    const editProfile = body.querySelector('[data-settings-edit-profile]');
    if (editProfile) editProfile.addEventListener('click', () => this.openProfile(true));

    const passwordForm = body.querySelector('#changePasswordForm');
    if (passwordForm) passwordForm.addEventListener('submit', async event => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(passwordForm).entries());
      const submit = passwordForm.querySelector('[type="submit"]');
      submit.disabled = true;
      let result;
      try {
        result = await API.changePassword(values.current_password, values.new_password, values.confirm_password);
      } catch (err) {
        Notifications.show(err.message || 'Password could not be changed.', 'error');
        submit.disabled = false;
        return;
      }
      Auth.csrfToken = result.csrf_token;
      Notifications.show('Password changed. Other sessions have been signed out.', 'success');
      try {
        const updated = await API.sessions();
        this._renderAccountSettings(updated.sessions || [], 'security', !!updated.truncated);
      } catch (err) {
        this._renderAccountSettings([], 'security');
        Notifications.show('Password changed, but session details could not be refreshed.', 'info');
      }
    });

    const logoutAll = body.querySelector('#logoutAllSessionsBtn');
    if (logoutAll) logoutAll.addEventListener('click', async () => {
      if (!window.confirm('Sign out of CineMind on every device, including this one?')) return;
      logoutAll.disabled = true;
      try {
        await API.logoutAll();
        Auth._clear();
        try { sessionStorage.removeItem(Auth._guestKey); } catch (_) {}
        Auth.showGateway();
        this._closeFeature();
      } catch (err) {
        Notifications.show(err.message || 'Sessions could not be revoked.', 'error');
        logoutAll.disabled = false;
      }
    });

    const deleteForm = body.querySelector('#deleteAccountForm');
    if (deleteForm) deleteForm.addEventListener('submit', async event => {
      event.preventDefault();
      const values = Object.fromEntries(new FormData(deleteForm).entries());
      if (values.confirmation !== 'DELETE MY ACCOUNT') {
        Notifications.show('Type DELETE MY ACCOUNT exactly to confirm.', 'error');
        return;
      }
      if (!window.confirm('This permanently deletes your CineMind account and its personal data. Continue?')) return;
      const submit = deleteForm.querySelector('[type="submit"]');
      submit.disabled = true;
      try {
        await API.deleteAccount(values.current_password, values.confirmation);
        Auth._clear();
        try { sessionStorage.removeItem(Auth._guestKey); } catch (_) {}
        Auth.showGateway();
        this._closeFeature();
      } catch (err) {
        Notifications.show(err.message || 'Account could not be deleted.', 'error');
        submit.disabled = false;
      }
    });
  },

  _closeFeature() {
    this.featureModal.classList.add('hidden');
    this.featureModalBody.innerHTML = '';
  },

  // generic result card used in feature tool panels
  _featureGridCard(movie) {
    const poster = Utils.poster(movie.Poster_Url) || Utils.placeholder(movie.Title);
    const ph = Utils.placeholder(movie.Title).replace(/'/g, "\\'");
    const genres = Utils.genres(movie.Genre);
    return `
      <div class="feat-item" data-movie-id="${Utils.esc(movie.movie_id)}">
        <div class="feat-poster-wrap">
          <img src="${poster}" alt="${Utils.esc(movie.Title)}" onerror="this.src='${ph}'"/>
        </div>
        <div class="feat-body">
          <div class="feat-title">${Utils.esc(movie.Title)}</div>
          <div class="feat-meta">
            <span class="star">★</span> ${Utils.rating(movie.Vote_Average)}
            <span>·</span> ${Utils.year(movie.Release_Date)}
            ${movie.Relevance != null ? `<span class="relevance">· ${Utils.simPercent(movie.Relevance)}</span>` : ''}
          </div>
        </div>
      </div>`;
  },

  // ---------- Watchlist ----------
  async openWatchlist() {
    const body = this._toolBody();
    body.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Loading watchlist…</div>';
    try {
      const data = await API.watchlist();
      const items = data.results || [];
      if (!items.length) {
        body.innerHTML =
          '<div class="empty-note">Your watchlist is empty. Open a movie and press “Watchlist” to save it here.</div>' +
          '<button class="btn btn-ghost btn-sm" id="wlBackBtn">← Back to movies</button>';
        const bb = document.getElementById('wlBackBtn');
        if (bb) bb.addEventListener('click', () => this._backHome());
        return;
      }
      body.innerHTML =
        `<div class="stat-strip">
           <div class="feature-stat"><b>${items.length}</b><span>Saved movies</span></div>
         </div>
         <div class="feature-grid">` +
        items.map(m => {
          const poster = Utils.poster(m.Poster_Url) || Utils.placeholder(m.Title);
          const ph = Utils.placeholder(m.Title).replace(/'/g, "\\'");
          const genres = Utils.genres(m.Genre);
          return `
            <div class="feat-item wl" data-movie-id="${Utils.esc(m.movie_id)}">
              <div class="feat-poster-wrap">
                <img src="${poster}" alt="${Utils.esc(m.Title)}" onerror="this.src='${ph}'"/>
              </div>
              <div class="feat-body">
                <div class="feat-title">${Utils.esc(m.Title)}</div>
                <div class="feat-meta">
                  <span class="star">★</span> ${Utils.rating(m.Vote_Average)}
                  <span>·</span> ${Utils.year(m.Release_Date)}
                  <span>·</span> ${Utils.esc(genres[0] || 'Film')}
                </div>
                <button class="btn btn-ghost btn-sm" data-remove-watchlist="${Utils.esc(m.movie_id)}">Remove</button>
              </div>
            </div>`;
        }).join('') +
        '</div>';
      body.querySelectorAll('[data-remove-watchlist]').forEach(btn => {
        btn.addEventListener('click', e => {
          e.stopPropagation();
          this.removeFromWatchlist(btn.dataset.removeWatchlist);
        });
      });
    } catch (err) {
      body.innerHTML = `<div class="error-box">${Utils.esc(err.message)}</div>`;
    }
  },

  async removeFromWatchlist(movieId) {
    try {
      await API.watchlistRemove(movieId);
      Notifications.show('Removed from watchlist.', 'success');
      this.openWatchlist();
    } catch (err) {
      this._showError(err.message);
    }
  },

  async _resolveTitles(list) {
    return Promise.all((list || []).map(async item => {
      try {
        const m = await API.movieDetails(item.movie_id);
        return m.Title || String(item.movie_id);
      } catch (_) {
        return String(item.movie_id);
      }
    }));
  },

  // ---------- Preferences ----------
  async openPreferences() {
    const body = this._toolBody();
    body.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Loading preferences…</div>';
    try {
      const p = await API.preferences();
      const stats = p.stats || {};
      const liked = await this._resolveTitles(p.liked_movies || []);
      const disliked = await this._resolveTitles(p.disliked_movies || []);
      const genres = p.preferred_genres || [];
      const themes = p.preferred_themes || [];

      const chipList = (arr, cls) => arr.length
        ? `<div class="feature-chips">${arr.map(x => `<span class="pref-chip ${cls}">${Utils.esc(x)}</span>`).join('')}</div>`
        : '<div class="empty-note">Nothing here yet.</div>';

      body.innerHTML = `
        <div class="stat-strip">
          <div class="feature-stat"><b>${stats.total_likes || 0}</b><span>Likes</span></div>
          <div class="feature-stat"><b>${stats.total_dislikes || 0}</b><span>Dislikes</span></div>
          <div class="feature-stat"><b>${stats.preferred_genre_count || 0}</b><span>Preferred genres</span></div>
        </div>
        <div class="feature-cols">
          <div class="feature-col">
            <div class="feature-block-title">Liked movies</div>
            ${chipList(liked, 'liked')}
          </div>
          <div class="feature-col">
            <div class="feature-block-title">Disliked movies</div>
            ${chipList(disliked, 'disliked')}
          </div>
        </div>
        <div class="feature-block-title">Preferred genres</div>
        ${chipList(genres, 'genre')}
        <div class="feature-block-title">Preferred themes</div>
        ${chipList(themes, 'theme')}
        <div class="feature-actions">
          <button class="btn btn-ghost btn-sm" id="prefsResetBtn">Reset preferences</button>
        </div>`;

      const reset = document.getElementById('prefsResetBtn');
      if (reset) reset.addEventListener('click', async () => {
        try {
          await API.prefsReset();
          Notifications.show('Preferences reset.', 'success');
          this.openPreferences();
        } catch (err) { this._showError(err.message); }
      });
    } catch (err) {
      body.innerHTML = `<div class="error-box">${Utils.esc(err.message)}</div>`;
    }
  },

  // ---------- Insights ----------
  async openInsights() {
    const body = this._toolBody();
    body.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Crunching insights…</div>';
    try {
      const ins = await API.insights();
      const genreBars = (list, empty) => {
        if (!list || !list.length) return `<div class="empty-note">${empty}</div>`;
        const max = Math.max(...list.map(g => g.count));
        return `<div class="genre-bars">${list.map(g => `
          <div class="genre-bar-row">
            <span class="genre-bar-label">${Utils.esc(g.genre || g)}</span>
            <span class="genre-bar-track"><i style="width:${max ? Math.round((g.count / max) * 100) : 0}%"></i></span>
            <span class="genre-bar-count">${g.count}</span>
          </div>`).join('')}</div>`;
      };
      body.innerHTML = `
        <div class="stat-strip">
          <div class="feature-stat"><b>${ins.total_searches || 0}</b><span>Searches</span></div>
          <div class="feature-stat"><b>${ins.total_recommendations || 0}</b><span>Recommendations</span></div>
          <div class="feature-stat"><b>${ins.total_likes || 0}</b><span>Likes</span></div>
          <div class="feature-stat"><b>${ins.total_dislikes || 0}</b><span>Dislikes</span></div>
          <div class="feature-stat"><b>${ins.watchlist_count || 0}</b><span>Watchlist</span></div>
        </div>
        <div class="feature-cols">
          <div class="feature-col">
            <div class="feature-block-title">Favourite genres</div>
            ${genreBars(ins.favorite_genres, 'Like movies to grow this list.')}
          </div>
          <div class="feature-col">
            <div class="feature-block-title">Most searched genres</div>
            ${genreBars(ins.most_searched_genres, 'No searches logged yet.')}
          </div>
        </div>
        <div class="feature-block-title">Preferred themes</div>
        ${(ins.preferred_themes || []).length
          ? `<div class="feature-chips">${ins.preferred_themes.map(t => `<span class="pref-chip theme">${Utils.esc(t)}</span>`).join('')}</div>`
          : '<div class="empty-note">Theme signals appear once you rate movies.</div>'}
        <div class="feature-block-title">Recently recommended</div>
        ${(ins.recently_recommended || []).length
          ? `<div class="feature-chips">${ins.recently_recommended.map(t => `<span class="genre-chip">${Utils.esc(t)}</span>`).join('')}</div>`
          : '<div class="empty-note">No recommendations logged yet — run a search to populate history.'}`;
    } catch (err) {
      body.innerHTML = `<div class="error-box">${Utils.esc(err.message)}</div>`;
    }
  },

  // ---------- Recommendation History ----------
  async openHistory() {
    const body = this._toolBody();
    body.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Loading history…</div>';
    try {
      const ins = await API.insights();
      const activity = ins.recent_activity || [];
      const typeLabel = {
        search: 'Search', recommend: 'Recommendation',
        whatif: 'What-If', feedback: 'Feedback', discovery: 'Discovery', preferences: 'Preferences',
      };
      body.innerHTML =
        `<div class="stat-strip">
           <div class="feature-stat"><b>${ins.history_count || 0}</b><span>Recommendations logged</span></div>
           <div class="feature-stat"><b>${activity.length}</b><span>Recent events</span></div>
         </div>` +
        (activity.length
          ? `<div class="timeline">${activity.map(a => {
              const t = a.timestamp ? a.timestamp.replace('T', ' ').slice(0, 16) : '';
              return `
                <div class="timeline-item">
                  <span class="timeline-dot"></span>
                  <div class="timeline-body">
                    <span class="timeline-type">${Utils.esc(typeLabel[a.type] || a.type)}</span>
                    <span class="timeline-label">${Utils.esc(a.label || '—')}</span>
                    <span class="timeline-time">${Utils.esc(t)}</span>
                  </div>
                </div>`;
            }).join('')}</div>`
          : '<div class="empty-note">No activity yet — search a movie to get started.</div>');
    } catch (err) {
      body.innerHTML = `<div class="error-box">${Utils.esc(err.message)}</div>`;
    }
  },

  // ---------- AI Discovery ----------
  openDiscovery() {
    const body = this._toolBody();
    body.innerHTML = `
      <form id="discoveryForm" class="feature-form">
        <input id="discoveryInput" type="text" placeholder="e.g. emotional sci-fi movies for a rainy night" autocomplete="off" />
        <button type="submit" class="btn btn-primary">Discover</button>
      </form>
      <div id="discoveryResults" class="movie-grid-feature"></div>`;
    const form = document.getElementById('discoveryForm');
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const q = document.getElementById('discoveryInput').value.trim();
      if (!q) { Notifications.show('Describe what you want to watch.', 'info'); return; }
      const wrap = document.getElementById('discoveryResults');
      wrap.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Discovering…</div>';
      try {
        const data = await API.aiDiscovery(q);
        const results = data.results || [];
        if (!results.length) {
          wrap.innerHTML = '<div class="empty-note">Nothing matched that description. Try different words.</div>';
          return;
        }
        wrap.className = 'movie-grid';
        wrap.innerHTML = results.map(m => this._featureGridCard(m)).join('');
      } catch (err) {
        wrap.className = 'movie-grid-feature';
        wrap.innerHTML = `<div class="error-box">${Utils.esc(err.message)}</div>`;
      }
    });
    setTimeout(() => { const i = document.getElementById('discoveryInput'); if (i) i.focus(); }, 60);
  },

  // ---------- What-If Recommendation ----------
  openWhatIf() {
    const body = this._toolBody();
    const dims = [
      ['action', 'Action'], ['romance', 'Romance'], ['emotion', 'Emotion'],
      ['scifi', 'Sci-Fi'], ['comedy', 'Comedy'], ['seriousness', 'Seriousness'],
    ];
    body.innerHTML = `
      <form id="whatIfForm" class="feature-form">
        <div class="whatif-grid">
          <div class="whatif-left">
            <label class="field-label" for="whatifMovie">Seed movie</label>
            <input id="whatifMovie" type="text" placeholder="e.g. Interstellar" autocomplete="off" />
            <label class="field-label" for="whatifPhrase">Natural-language tweak (optional)</label>
            <input id="whatifPhrase" type="text" placeholder="e.g. like Inception but more action" autocomplete="off" />
            <label class="field-label" for="whatifN">How many results?</label>
            <select id="whatifN" class="field-select">${[4, 6, 8, 10].map(n => `<option value="${n}"${n === 8 ? ' selected' : ''}>${n}</option>`).join('')}</select>
          </div>
          <div class="whatif-right">
            ${dims.map(([k, label]) => `
              <div class="slider-row">
                <label>${label}</label>
                <input type="range" min="0" max="100" value="0" data-dim="${k}" />
                <span class="slider-val" id="whatifVal-${k}">0</span>
              </div>`).join('')}
          </div>
        </div>
        <button type="submit" class="btn btn-primary">Generate What-If</button>
      </form>
      <div id="whatifResults" class="feature-section"></div>`;

    body.querySelectorAll('input[type=range]').forEach(r => {
      r.addEventListener('input', () => {
        const v = document.getElementById('whatifVal-' + r.dataset.dim);
        if (v) v.textContent = r.value;
      });
    });

    const form = document.getElementById('whatIfForm');
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const movie = document.getElementById('whatifMovie').value.trim();
      const phrase = document.getElementById('whatifPhrase').value.trim();
      if (!movie && !phrase) { Notifications.show('Enter a seed movie or a phrase.', 'info'); return; }
      const payload = { movie, n: Number(document.getElementById('whatifN').value), phrase: phrase || null };
      body.querySelectorAll('input[type=range]').forEach(r => { payload[r.dataset.dim] = Number(r.value); });
      const wrap = document.getElementById('whatifResults');
      wrap.innerHTML = '<div class="feature-loading"><div class="spinner"></div> Re-ranking the neighbourhood…</div>';
      try {
        const data = await API.whatIf(payload);
        wrap.innerHTML = this._whatIfResultsHTML(data);
        this._reasonsCache = {};
        (data.recommendations || []).forEach(m => { if (m.Reasons) this._reasonsCache[m.movie_id] = m.Reasons; });
      } catch (err) {
        wrap.innerHTML = `<div class="error-box">${Utils.esc(err.message)}</div>`;
      }
    });
  },

  _whatIfResultsHTML(data) {
    const sel = data.selected_movie;
    const recs = data.recommendations || [];
    const w = data.weights || {};
    const active = Object.keys(w).filter(k => Number(w[k]) > 0);
    const weightsNote = active.length
      ? `<div class="feature-chips">${active.map(k => `<span class="genre-chip">${Utils.esc(k)} ${w[k]}</span>`).join('')}</div>`
      : '';
    return `
      <div class="section-head">
        <h3 class="section-title"><span class="title-glow">What-If Results</span></h3>
      </div>
      ${sel ? `<div class="feature-note">Seeded from <b>${Utils.esc(sel.Title)}</b></div>` : ''}
      ${weightsNote}
      <div class="rec-grid">${recs.map((m, i) => this._recCardHTML(m, i + 1)).join('') || '<p class="empty-note">No results returned.</p>'}</div>`;
  },

  // ---------- Chatbot ----------
  _mascot(type, detail) {
    try {
      document.dispatchEvent(new CustomEvent('cinemind:mascot', {
        detail: Object.assign({ type }, detail || {}),
      }));
    } catch (_) {}
  },

  _toggleChat(open) {
    if (open) {
      this.chatPanel.classList.add('open');
      this.chatLauncher.classList.add('open');
      this.chatLauncher.setAttribute('aria-expanded', 'true');
      if (this._syncChatViewport) this._syncChatViewport();
      setTimeout(() => this.chatInput.focus(), 280);
    } else {
      this.chatPanel.classList.remove('open');
      this.chatLauncher.classList.remove('open');
      this.chatLauncher.setAttribute('aria-expanded', 'false');
      if (this._syncChatViewport) this._syncChatViewport();
    }
    this._mascot(open ? 'chat-open' : 'chat-close');
  },

  _welcomeChat() {
    this._addChatMessage('bot',
      "Hi! I'm CineMind 🎬 Ask for a mood, genre, or a movie you like — " +
      "'Suggest something funny', 'Aaj kuch thriller batao', or " +
      "'5 movies like Interstellar'. Then try 'more action' or 'another one'."
    );
  },

  _addChatMessage(role, text, kind = '') {
    const el = document.createElement('div');
    el.className = 'msg ' + role + (kind ? ' ' + kind : '');
    el.textContent = text;
    this.chatMessages.appendChild(el);
    this.chatMessages.scrollTop = this.chatMessages.scrollHeight;
    return el;
  },

  _addTyping() {
    const el = document.createElement('div');
    el.className = 'msg bot typing';
    el.innerHTML = '<span class="dot"></span><span class="dot"></span><span class="dot"></span>';
    this.chatMessages.appendChild(el);
    this.chatMessages.scrollTop = this.chatMessages.scrollHeight;
    return el;
  },

  _renderChatSuggestions(items) {
    const wrap = document.getElementById('chatSuggestions');
    if (!wrap || !Array.isArray(items) || !items.length) return;
    wrap.innerHTML = '';
    items.slice(0, 6).forEach(text => {
      const value = String(text || '').trim();
      if (!value) return;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'quick-reply';
      btn.textContent = value;
      btn.dataset.msg = value;
      btn.addEventListener('click', () => {
        this.chatInput.value = value;
        this.sendChat();
      });
      wrap.appendChild(btn);
    });
  },

  _addChatMovies(movies) {
    if (!movies || movies.length === 0) return;
    const wrap = document.createElement('div');
    wrap.className = 'chat-movies';
    movies.forEach(m => {
      const poster = Utils.poster(m.Poster_Url) || Utils.placeholder(m.Title);
      const ph = Utils.placeholder(m.Title).replace(/'/g, "\\'");
      if (m.Reasons) this._reasonsCache[m.movie_id] = m.Reasons;
      const card = document.createElement('div');
      card.className = 'chat-movie';
      card.dataset.movieId = m.movie_id;
      card.setAttribute('role', 'button');
      card.setAttribute('tabindex', '0');
      card.setAttribute('aria-label', `Open details for ${m.Title || 'this movie'}`);
      card.innerHTML =
        `<img src="${poster}" alt="${Utils.esc(m.Title)}" onerror="this.src='${ph}'" />` +
        `<div class="cm-title">${Utils.esc(m.Title)}</div>`;
      card.addEventListener('keydown', e => {
        if (e.target !== card) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          this.openMovieDetails(m.movie_id, { reasons: this._reasonsCache[m.movie_id] });
        }
      });
      if (m.Reasons && Array.isArray(m.Reasons.reasons) && m.Reasons.reasons.length) {
        const why = document.createElement('span');
        why.className = 'cm-why';
        why.textContent = m.Reasons.reasons[0];
        card.appendChild(why);
      }
      if (m.Reasons && Array.isArray(m.Reasons.reasons) && m.Reasons.reasons.length) {
        const whyBtn = document.createElement('button');
        whyBtn.type = 'button';
        whyBtn.className = 'cm-why-btn';
        whyBtn.dataset.chatWhy = String(m.movie_id);
        whyBtn.textContent = 'Why this?';
        whyBtn.setAttribute('aria-label', `Why ${m.Title || 'this movie'} was recommended`);
        whyBtn.addEventListener('click', e => {
          e.stopPropagation();
          this._showChatWhy(m);
        });
        card.appendChild(whyBtn);
      }
      wrap.appendChild(card);
    });
    this.chatMessages.appendChild(wrap);
    this.chatMessages.scrollTop = this.chatMessages.scrollHeight;
  },

  _showChatWhy(movie) {
    const reasons = movie && movie.Reasons && Array.isArray(movie.Reasons.reasons)
      ? movie.Reasons.reasons.slice(0, 3)
      : [];
    const title = movie && movie.Title ? movie.Title : 'this movie';
    const text = reasons.length
      ? `Why ${title}: ${reasons.join(' ')}`
      : `I picked ${title} from the local catalogue for this request.`;
    this._addChatMessage('bot', text, 'insight explain');
  },

  _chatInsightKind(text) {
    const value = String(text || '').toLowerCase();
    if (value.includes('movie taste') || value.includes('taste profile') || value.includes('पसंद')) return 'insight taste';
    if (value.includes('watchlist') || value.includes('वॉचलिस्ट')) return 'insight watchlist';
    if (value.startsWith('why ') || value.startsWith("here's why") || value.includes('kyun fit') || value.includes('क्यों उपयुक्त')) return 'insight explain';
    return '';
  },

  async sendChat() {
    const msg = this.chatInput.value.trim();
    if (!msg) return;
    this.chatInput.value = '';
    this._addChatMessage('user', msg);
    this._mascot('chat-send');
    const typing = this._addTyping();
    const personalized = (window.Auth && Auth.user) ? this.chatPersonalized : false;
    try {
      const data = await API.chat(
        msg,
        this.chatHistory,
        this.chatExcludeTitles,
        personalized,
        this.chatLastRecommendations
      );
      typing.remove();
      this._mascot('chat-reply', { count: (data.recommendations || []).length });
      this.chatHistory.push(msg);
      this.chatHistory = this.chatHistory.slice(-5);
      this._addChatMessage('bot', data.reply || '(no reply)', this._chatInsightKind(data.reply));
      if (data.suggestions && data.suggestions.length) {
        this._renderChatSuggestions(data.suggestions);
      }
      if (data.recommendations && data.recommendations.length > 0) {
        // Accumulate titles across turns so the bot never re-suggests a
        // movie it already showed; keep the 20 most recent exclusions.
        this.chatExcludeTitles = [...new Set([
          ...this.chatExcludeTitles,
          ...data.recommendations.map(m => m.Title).filter(Boolean),
        ])].slice(-20);
        // Keep small references so follow-ups like "isko like karo"
        // can resolve the last shown movie without server state.
        this.chatLastRecommendations = data.recommendations
          .slice(0, 10)
          .map(m => ({ movie_id: m.movie_id, title: m.Title }))
          .filter(item => item.movie_id !== undefined || item.title);
        this._addChatMessage('bot', 'Here are the movies I found:');
        this._addChatMovies(data.recommendations);
      }
    } catch (err) {
      typing.remove();
      this._mascot('chat-error');
      this._addChatMessage('bot', 'Sorry, something went wrong: ' + err.message);
    }
  },

  // ---------- Home page rows (carousel + trending + top rated + curated) ----------
  // Backend returns sorted rows (sort_by=popularity / rating / newest / gems /
  // favorites); the frontend only applies presentation filtering (min votes).
  async _loadHomeRows() {
    try {
      const [trendingRes, ratedRes, newestRes, gemsRes, worldRes, favRes] = await Promise.all([
        API.movies(14, 'popularity'),
        API.movies(100, 'rating'),
        API.movies(14, 'newest'),
        API.movies(14, 'gems', { minVotes: 150 }),
        API.movies(14, 'popularity', { notLang: 'en' }),
        API.movies(14, 'favorites'),
      ]);
      const trending = trendingRes.results || [];
      if (trending.length === 0) {
        document.getElementById('welcomeSection').classList.remove('hidden');
        return;
      }
      const ratedAll = ratedRes.results || [];
      // Top Rated = min 500 votes for quality (globally highest rated)
      const topRated = ratedAll
        .filter(m => (Number(m.Vote_Count) || 0) >= 500)
        .slice(0, 14);

      // Carousel = top 10 by popularity (auto-scrolling)
      this._renderCarousel(trending.slice(0, 10));
      // Trending row
      this._renderRow('trendingRow', trending.slice(0, 14), 'trendingCount');
      document.getElementById('trendingSection').classList.remove('hidden');
      // Top Rated row (Netflix-style big rank numbers)
      if (topRated.length) {
        this._renderRow('topRatedRow', topRated.slice(0, 14), 'topRatedCount', true);
        document.getElementById('topRatedSection').classList.remove('hidden');
      }

      // New Releases — most recent films in the catalogue
      this._renderRowHelper('newReleasesRow', 'newReleasesSection', 'newReleasesCount',
        (newestRes.results || []).slice(0, 14));
      // Hidden Gems — highly rated yet low popularity (min 150 votes)
      this._renderRowHelper('gemsRow', 'gemsSection', 'gemsCount',
        (gemsRes.results || []).slice(0, 14));
      // Around the World — popular non-English films
      this._renderRowHelper('worldRow', 'worldSection', 'worldCount',
        (worldRes.results || []).slice(0, 14));
      // Fan Favorites — the most-voted movies
      this._renderRowHelper('favoritesRow', 'favoritesSection', 'favoritesCount',
        (favRes.results || []).slice(0, 14));

      // Personalized row + dynamic genre rows (best-effort, never block)
      this._loadForYouRow();
      this._loadRecentlyViewedRow();
      this._loadGenreRows();
    } catch (err) {
      console.warn('Home rows failed to load:', err);
      document.getElementById('welcomeSection').classList.remove('hidden');
    }
  },

  // Render one curated home row and reveal its section only if it has cards.
  _renderRowHelper(rowId, sectionId, countId, movies) {
    if (!movies || movies.length === 0) return;
    this._renderRow(rowId, movies, countId);
    const section = document.getElementById(sectionId);
    if (section) section.classList.remove('hidden');
  },

  // "Made for You" — personalized row built from preferred genres (hidden
  // until the user has liked at least one movie).
  async _loadForYouRow() {
    const section = document.getElementById('forYouSection');
    if (!section) return;
    try {
      const [prefs, saved] = await Promise.all([API.preferences(), API.watchlist()]);
      const topGenres = (prefs.preferred_genres || []).slice(0, 2);
      if (!topGenres.length) {
        section.classList.add('hidden');
        return;
      }
      const excludedIds = new Set([
        ...(prefs.liked_movies || []),
        ...(prefs.disliked_movies || []),
        ...(saved.results || []),
      ].map(movie => String(movie.movie_id ?? '')).filter(Boolean));
      const excludedTitles = new Set((prefs.disliked_movies || [])
        .map(movie => String(movie.title || movie.Title || '').trim().toLocaleLowerCase())
        .filter(Boolean));
      const seen = {};
      const results = [];
      for (const g of topGenres) {
        const res = await API.movies(20, 'popularity', { genre: g, minVotes: 50 });
        (res.results || []).filter(movie =>
          !excludedIds.has(String(movie.movie_id ?? '')) &&
          !excludedTitles.has(String(movie.Title || '').trim().toLocaleLowerCase())
        ).forEach(m => {
          const k = String(m.movie_id);
          if (!seen[k]) { seen[k] = true; results.push(m); }
        });
        if (results.length >= 14) break;
      }
      if (!results.length) {
        section.classList.add('hidden');
        return;
      }
      this._renderRow('forYouRow', results.slice(0, 14), 'forYouCount');
      section.classList.remove('hidden');
    } catch (err) {
      section.classList.add('hidden');
      console.warn('For You row failed to load:', err);
    }
  },

  // "Recently Viewed" — distinct movies the visitor opened, newest first.
  // Guest views are shared; signed-in views are account-scoped.
  async _loadRecentlyViewedRow() {
    const section = document.getElementById('recentlyViewedSection');
    if (!section) return;
    try {
      const res = await API.recentlyViewed(14);
      const movies = (res.results || []).slice(0, 14);
      if (!movies.length) {
        section.classList.add('hidden');
        return;
      }
      this._renderRow('recentlyViewedRow', movies, 'recentlyViewedCount');
      section.classList.remove('hidden');
    } catch (err) {
      section.classList.add('hidden');
      console.warn('Recently viewed row failed to load:', err);
    }
  },

  // Dynamic genre rows — a short rotating set so the homepage always feels
  // fresh, while every pick stays grounded in the local catalogue.
  _genreRowConfig: [
    { term: 'Science Fiction', icon: '🛸', label: 'Sci-Fi & Beyond' },
    { term: 'Action',          icon: '🥋', label: 'Action Packed' },
    { term: 'Romance',         icon: '💞', label: 'Love Stories' },
    { term: 'Animation',       icon: '🎨', label: 'Animation & Family' },
  ],

  async _loadGenreRows() {
    const container = document.getElementById('genreRowsContainer');
    if (!container) return;
    // Rotate a 3-slice window every day so the mix changes without reloading.
    const dayIndex = Math.floor(Date.now() / 86400000) % this._genreRowConfig.length;
    const picks = [0, 1, 2].map(i =>
      this._genreRowConfig[(dayIndex + i) % this._genreRowConfig.length]
    );
    const html = [];
    for (const cfg of picks) {
      try {
        const res = await API.movies(14, 'popularity', { genre: cfg.term, minVotes: 100 });
        const movies = (res.results || []).slice(0, 14);
        if (movies.length < 4) continue;
        html.push(this._genreRowHTML(cfg, movies));
      } catch (err) {
        console.warn('Genre row failed:', cfg.term, err);
      }
    }
    if (!html.length) return;
    container.innerHTML = html.join('');
    container.classList.remove('hidden');
  },

  _genreRowHTML(cfg, movies) {
    const cards = movies.map(m => {
      const poster = Utils.poster(m.Poster_Url) || Utils.placeholder(m.Title);
      const ph = Utils.placeholder(m.Title).replace(/'/g, "\\'");
      return `
        <div class="row-card" data-movie-id="${Utils.esc(m.movie_id)}">
          <div class="poster-wrap">
            <img src="${poster}" alt="${Utils.esc(m.Title)}" onerror="this.src='${ph}'" />
          </div>
          <div class="row-card-body">
            <div class="row-card-title">${Utils.esc(m.Title)}</div>
            <div class="row-card-meta">
              <span class="star">★</span> ${Utils.rating(m.Vote_Average)}
              <span>·</span>
              <span>${Utils.year(m.Release_Date)}</span>
            </div>
          </div>
        </div>`;
    }).join('');
    return `
      <section class="row-section">
        <div class="row-header">
          <h3 class="row-title"><span class="row-icon">${cfg.icon}</span> ${Utils.esc(cfg.label)}</h3>
          <span class="row-sub">curated from local catalogue</span>
        </div>
        <div class="row-scroll">${cards}</div>
      </section>`;
  },

  // Catalogue count shown on the gateway and welcome screen comes from /api.
  async _loadStats() {
    try {
      const info = await API.apiInfo();
      const movies = Number(info.movies_indexed);
      if (isNaN(movies)) return;
      const count = movies.toLocaleString();
      ['gatewayFilmCount', 'welcomeCount'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.textContent = count;
      });
    } catch (err) {
      console.warn('Stats failed to load, keeping defaults:', err);
    }
  },

  // Carousel = auto-scrolling top movies (duplicate the list for seamless loop)
  _renderCarousel(movies) {
    const track = document.getElementById('carouselTrack');
    const doubled = [...movies, ...movies]; // duplicate for infinite scroll
    track.innerHTML = doubled.map((m, i) => {
      const poster = Utils.poster(m.Poster_Url) || Utils.placeholder(m.Title);
      const ph = Utils.placeholder(m.Title).replace(/'/g, "\\'");
      const rank = i % movies.length + 1;
      return `
        <div class="carousel-card" data-movie-id="${m.movie_id}">
          <img src="${poster}" alt="${Utils.esc(m.Title)}" onerror="this.src='${ph}'" />
          <div class="carousel-overlay">
            <div class="carousel-title">${Utils.esc(m.Title)}</div>
            <div class="carousel-meta">★ ${Utils.rating(m.Vote_Average)} · ${Utils.year(m.Release_Date)}</div>
          </div>
          <span class="carousel-rank">#${rank}</span>
        </div>`;
    }).join('');
  },

  // Horizontal scroll row (Trending / Top Rated)
  _renderRow(containerId, movies, countId, bigRank) {
    const container = document.getElementById(containerId);
    const countEl = document.getElementById(countId);
    if (countEl) countEl.textContent = '(' + movies.length + ')';
    container.innerHTML = movies.map((m, i) => {
      const poster = Utils.poster(m.Poster_Url) || Utils.placeholder(m.Title);
      const ph = Utils.placeholder(m.Title).replace(/'/g, "\\'");
      const rankBadge = bigRank
        ? '<span class="row-rank" style="display:none"></span>'
        : `<span class="row-rank">${i + 1}</span>`;
      return `
        <div class="row-card${bigRank ? ' big-rank' : ''}" data-movie-id="${m.movie_id}"${bigRank ? ` data-rank="${i + 1}"` : ''}>
          <div class="poster-wrap">
            <img src="${poster}" alt="${Utils.esc(m.Title)}" onerror="this.src='${ph}'" />
            ${rankBadge}
          </div>
          <div class="row-card-body">
            <div class="row-card-title">${Utils.esc(m.Title)}</div>
            <div class="row-card-meta">
              <span class="star">★</span> ${Utils.rating(m.Vote_Average)}
              <span>·</span>
              <span>${Utils.year(m.Release_Date)}</span>
            </div>
          </div>
        </div>`;
    }).join('');
  },
};
