import { createAuthClient } from '@neon/auth';

// Reverse-proxy Managed Better Auth through the VESTRA origin so its
// HttpOnly session cookie remains first-party in the browser.
const authClient = createAuthClient(`${window.location.origin}/api/auth`);

const app = document.querySelector('#app');
const nav = document.querySelector('.nav-links');
const menuToggle = document.querySelector('.menu-toggle');
const initialLoader = document.querySelector('#initial-loader');
const MAX_IMAGE_BYTES = 4 * 1024 * 1024;
const ALLOWED_IMAGE_TYPES = ['image/jpeg', 'image/png'];
const API_ORIGIN = window.VESTRA_API_ORIGIN || (location.port === '8001' ? 'http://127.0.0.1:8000' : '');
let stylistRecommendations = [];
let wardrobeItems = [];
let wardrobeCategory = 'all';
let composerItems = [];
let composerSlots = { top: null, bottom: null, dress: null, outerwear: null, footwear: null, accessory: null };
let composerEditingId = null;
let composerPreferences = null;
let currentUser = null;
let authMode = 'signin';
let authReady = false;

async function readCurrentSession() {
  if (!authClient) {
    currentUser = null;
    return;
  }
  try {
    const { data, error } = await authClient.getSession();
    if (error) throw error;
    currentUser = data?.user || null;
  } catch {
    currentUser = null;
  }
}

async function getAccessToken() {
  if (!authClient) throw new Error('Account sign-in is not configured yet. Please try again later.');
  const { data, error } = await authClient.token();
  if (error || !data?.token) {
    currentUser = null;
    updateAccountLink();
    throw new Error('Your session has expired. Sign in again to continue.');
  }
  return data.token;
}

async function apiFetch(path, options = {}) {
  try {
    const headers = new Headers(options.headers || {});
    if (path !== '/api/health') {
      const token = await getAccessToken();
      headers.set('Authorization', `Bearer ${token}`);
    }
    return await fetch(`${API_ORIGIN}${path}`, { ...options, headers });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error(`VESTRA could not reach the FastAPI server at ${API_ORIGIN || 'this origin'}. Start the backend and try again.`);
    }
    throw error;
  }
}

function updateAccountLink() {
  const link = document.querySelector('#account-link');
  if (!link) return;
  link.textContent = currentUser ? (currentUser.name || 'My account') : 'Sign in';
  link.setAttribute('aria-label', currentUser ? 'Open account settings' : 'Sign in to VESTRA');
}

function apiErrorMessage(data, fallback) {
  if (typeof data?.detail === 'string') return data.detail;
  if (data?.detail?.message) return data.detail.message;
  if (Array.isArray(data?.detail)) return data.detail.map(error => error.msg || 'Invalid request').join(' ');
  return data?.message || fallback;
}

function beginButtonLoading(button, label) {
  if (!button || button.dataset.loading === 'true') return () => {};
  const previousText = button.textContent;
  const previousDisabled = button.disabled;
  button.dataset.loading = 'true';
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  button.textContent = label;
  return () => {
    delete button.dataset.loading;
    button.disabled = previousDisabled;
    button.removeAttribute('aria-busy');
    button.textContent = previousText;
  };
}

function beginFormSubmission(form, label) {
  if (form.dataset.submitting === 'true') return null;
  const button = form.querySelector('button[type="submit"]');
  if (!button) return null;
  form.dataset.submitting = 'true';
  const restoreButton = beginButtonLoading(button, label);
  return () => {
    delete form.dataset.submitting;
    restoreButton();
  };
}

async function runWithButtonLoading(button, label, action) {
  if (button.dataset.loading === 'true') return;
  const restoreButton = beginButtonLoading(button, label);
  try {
    await action();
  } finally {
    restoreButton();
  }
}

function accountView() {
  if (currentUser) {
    return `<section class="workspace account-page"><span class="eyebrow">YOUR VESTRA PROFILE</span><h1>Your style,<br /><em>your space.</em></h1><p>Your wardrobe, saved looks and favourites are linked to this account and can be opened from your other devices.</p><div class="workspace-panel account-panel"><span class="eyebrow">SIGNED IN</span><h3>${escapeHtml(currentUser.name || 'VESTRA member')}</h3><p>${escapeHtml(currentUser.email || '')}</p><button class="button button-secondary" id="sign-out-button" type="button">Sign out</button></div></section>`;
  }
  const signingUp = authMode === 'signup';
  return `<section class="workspace account-page"><span class="eyebrow">YOUR PERSONAL STYLE ACCOUNT</span><h1>Make it<br /><em>personal.</em></h1><p>Create an account once and start with a ready-made closet: 12 sample garments and 4 saved outfits. Edit them, remove them or add your own whenever you like. Your changes stay private and sync across your devices.</p><div class="workspace-panel account-panel"><div class="account-tabs"><button type="button" class="account-tab ${!signingUp ? 'active' : ''}" data-auth-mode="signin">Sign in</button><button type="button" class="account-tab ${signingUp ? 'active' : ''}" data-auth-mode="signup">Create account</button></div><form id="account-form" class="account-form">${signingUp ? '<label>Your name<input name="name" type="text" maxlength="80" autocomplete="name" required /></label>' : ''}<label>Email address<input name="email" type="email" maxlength="254" autocomplete="email" required /></label><label>Password<input name="password" type="password" minlength="8" maxlength="128" autocomplete="${signingUp ? 'new-password' : 'current-password'}" required /></label><button class="button" type="submit">${signingUp ? 'Create account ↗' : 'Sign in ↗'}</button><p class="status" id="account-status" role="status">Secure sign-in keeps your wardrobe private across devices.</p></form></div></section>`;
}

const protectedRoutes = new Set(['try-on', 'wardrobe', 'stylist', 'composer']);

const views = {
  home: () => `
    <section class="hero" id="home">
      <div class="hero-copy">
        <span class="eyebrow"><span class="eyebrow-pulse" aria-hidden="true"></span> THE NEXT EXPRESSION OF YOU</span>
        <h1>Get dressed<br />for <em>what’s next.</em></h1>
        <p>Your wardrobe, seen differently. VESTRA brings virtual try-on, thoughtful outfit building and your personal archive into one considered space.</p>
        <div class="hero-actions"><a class="button" href="#try-on">Enter the studio <span aria-hidden="true">↗</span></a><a class="hero-text-link" href="#platform">Discover VESTRA <span aria-hidden="true">↓</span></a></div>
        <div class="hero-footnote"><span><span class="signal-dot" aria-hidden="true"></span> YOUR STYLE, IN A NEW DIMENSION</span><span>01 — 04 / PLATFORM</span></div>
      </div>
      <div class="hero-art" role="img" aria-label="Abstract digital fashion portrait in a luminous fitting studio">
        <div class="hero-visual-shell">
          <div class="hero-grid" aria-hidden="true"></div>
          <div class="hero-orbit orbit-outer" aria-hidden="true"></div>
          <div class="hero-orbit orbit-inner" aria-hidden="true"></div>
          <div class="hero-glow" aria-hidden="true"></div>
          <span class="art-label">VES / STUDIO 01 <span>—</span> DIGITAL FITTING</span>
          <div class="silhouette" aria-hidden="true"><div class="head"></div><div class="body"></div></div>
          <div class="hero-side-label" aria-hidden="true"><span>FORM / 001</span><span>PERSONAL BY DESIGN</span></div>
          <div class="hero-info-card"><span class="info-kicker"><span class="signal-dot" aria-hidden="true"></span> YOUR DIGITAL STUDIO</span><strong>See the possibility.</strong><span>Virtual try-on, made personal.</span></div>
          <div class="hero-art-index" aria-hidden="true"><span>V</span><span>EST. 2026</span></div>
        </div>
      </div>
    </section>
    <section class="section platform-section" id="platform">
      <div class="section-kicker"><span class="eyebrow">A PERSONAL STYLE SYSTEM</span><span>BUILT AROUND YOUR REAL WARDROBE</span></div>
      <div class="section-head"><h2>Your world.<br /><em>Well dressed.</em></h2><p>Four connected ways to bring more intention to getting dressed. Always grounded in your own wardrobe.</p></div>
      <div class="feature-grid">
        <a class="feature-card" href="#try-on"><span class="feature-icon" aria-hidden="true">↗</span><span class="card-number">01 / STUDIO</span><p>Step into a more personal fitting room.</p><h3>Virtual<br />Try-On</h3><span class="feature-link" aria-hidden="true">Explore studio ↗</span></a>
        <a class="feature-card" href="#wardrobe"><span class="feature-icon" aria-hidden="true">◈</span><span class="card-number">02 / ARCHIVE</span><p>Give every piece a place and a point of view.</p><h3>Digital<br />Wardrobe</h3><span class="feature-link" aria-hidden="true">Open archive ↗</span></a>
        <a class="feature-card" href="#stylist"><span class="feature-icon" aria-hidden="true">✳</span><span class="card-number">03 / DIRECTION</span><p>Compose looks from the pieces you own.</p><h3>Personal<br />Stylist</h3><span class="feature-link" aria-hidden="true">Find a direction ↗</span></a>
        <a class="feature-card" href="#composer"><span class="feature-icon" aria-hidden="true">＋</span><span class="card-number">04 / COMPOSITION</span><p>Build, save and revisit your combinations.</p><h3>Outfit<br />Composer</h3><span class="feature-link" aria-hidden="true">Compose a look ↗</span></a>
      </div>
      <div class="platform-note"><span>STARTER CLOSET INCLUDED</span><span>12 SAMPLE PIECES · 4 READY-MADE LOOKS <span aria-hidden="true">↗</span></span></div>
    </section>`,
  account: accountView,
  'try-on': tryOnView,
  stylist: stylistView,
  composer: composerView,
  wardrobe: () => `<section class="workspace"><span class="eyebrow">04 / Your archive</span><h1>Digital<br /><em>wardrobe.</em></h1><p>Start styling right away with a ready-made collection. Make it yours by editing, removing or adding pieces from your own closet.</p><div class="starter-kit-banner"><span class="eyebrow">READY FROM DAY ONE</span><strong>12 sample garments · 4 saved looks</strong><p>This is a demo starter closet, not a claim about what you own. Personalise it whenever you are ready.</p></div><div class="workspace-panel"><h3>Add your own piece</h3><form id="wardrobe-form"><input name="name" placeholder="Piece name" required maxlength="100" /><select name="category"><option>Outerwear</option><option>Top</option><option>Bottom</option><option>Dress</option><option>Accessory</option><option>Footwear</option></select><input name="color" placeholder="Colour" required maxlength="50" /><input name="image_url" placeholder="Image URL (optional)" maxlength="500" /><button class="button" type="submit">Add piece</button></form><div class="status" id="wardrobe-status">Loading your archive…</div><div class="wardrobe-list" id="wardrobe-list"></div></div></section>`
};

function tryOnView() {
  return `<section class="workspace try-on-page">
    <span class="eyebrow">02 / Virtual try-on studio</span>
    <h1>The fitting room,<br /><em>reimagined.</em></h1>
    <p>See a considered look before you commit. Add a consenting adult’s photograph and one garment image to begin.</p>
    <form class="try-on-form" id="try-on-form" novalidate>
      <div class="upload-grid">
        <label class="upload-card" for="person-image">
          <span class="upload-label">01 / ADULT PHOTO</span>
          <input id="person-image" name="person_image" type="file" accept="image/jpeg,image/png" required />
          <span class="upload-content"><span class="upload-icon">◌</span><strong>Choose a photograph</strong><small>JPEG or PNG / max 4 MB</small></span>
          <span class="image-preview hidden"><img alt="Adult photo preview" /><span class="file-name"></span></span>
        </label>
        <label class="upload-card" for="garment-image">
          <span class="upload-label">02 / GARMENT</span>
          <input id="garment-image" name="garment_image" type="file" accept="image/jpeg,image/png" required />
          <span class="upload-content"><span class="upload-icon">＋</span><strong>Choose a garment</strong><small>JPEG or PNG / max 4 MB</small></span>
          <span class="image-preview hidden"><img alt="Garment preview" /><span class="file-name"></span></span>
        </label>
      </div>
      <label class="consent-row">
        <input id="try-on-consent" name="consent" type="checkbox" value="true" />
        <span>I confirm that the photograph shows a consenting adult and that I have permission to use this image for a virtual try-on.</span>
      </label>
      <div class="try-on-actions">
        <button class="button try-on-button" id="try-on-submit" type="submit" disabled>Try on garment ↗</button>
        <span class="status" id="try-on-status" role="status">Add both images and confirm consent to continue.</span>
      </div>
    </form>
    <div class="try-on-result" id="try-on-result" aria-live="polite">
      <div class="try-on-result-heading">
        <span class="eyebrow">03 / Result</span>
        <span class="result-reference">VES / FITTING ROOM</span>
      </div>
      <h2>Your fitting preview.</h2>
      <p id="try-on-result-message">Your result will appear here after you upload both images and start your fitting.</p>
      <div class="try-on-result-placeholder" id="try-on-result-placeholder" aria-hidden="true">
        <span class="result-orbit"></span>
        <span class="result-figure"><i></i><b></b></span>
        <small>RESULT PREVIEW</small>
      </div>
      <div class="try-on-processing hidden" id="try-on-processing" role="status" aria-live="polite">
        <span class="try-on-progress-ring" aria-hidden="true"></span>
        <strong>CREATING YOUR VIRTUAL LOOK...</strong>
        <span>Processing with the virtual try-on provider. This may take a moment.</span>
      </div>
      <img id="try-on-result-image" class="result-image hidden" alt="Virtual try-on result" />
    </div>
  </section>`;
}

function stylistView() {
  return `<section class="workspace stylist-page"><span class="eyebrow">03 / Rule-based stylist studio</span><h1>A point of view,<br /><em>made personal.</em></h1><p>Choose a direction and VESTRA will compose looks from the pieces already in your Digital Wardrobe. No invented inventory, no pretend AI — just considered rules and your actual archive.</p><form class="stylist-form" id="stylist-form"><div class="stylist-controls"><label>Occasion<select name="occasion"><option value="everyday">Everyday</option><option value="work">Work</option><option value="evening">Evening</option><option value="weekend">Weekend</option><option value="travel">Travel</option></select></label><label>Style preference<select name="style_preference"><option value="minimal">Minimal</option><option value="classic">Classic</option><option value="relaxed">Relaxed</option><option value="statement">Statement</option><option value="romantic">Romantic</option></select></label><label>Colour preference<select name="colour_preference"><option value="any">Any palette</option><option value="neutral">Neutrals</option><option value="monochrome">Monochrome</option><option value="warm">Warm tones</option><option value="cool">Cool tones</option><option value="contrast">Contrast</option></select></label></div><div class="try-on-actions"><button class="button" type="submit">Compose looks ↗</button><button class="button button-secondary" id="regenerate-stylist" type="button">Regenerate ↻</button><span class="status" id="stylist-status" role="status">Select a direction to begin.</span></div></form><section class="recommendation-area" id="stylist-results"><div class="stylist-loading hidden" id="stylist-loading" role="status"><span class="stylist-sparkle" aria-hidden="true">✳</span><span id="stylist-loading-message"></span></div><div class="section-head"><h2>Considered<br /><em>combinations.</em></h2><p id="stylist-results-message">Your recommendations will be built from the archive.</p></div><div class="outfit-grid" id="outfit-list"></div></section><section class="favorites-area"><div class="section-head"><h2>Saved<br /><em>favourites.</em></h2><p>Keep the combinations you want to return to.</p></div><div class="outfit-grid" id="favorite-list"><p class="status">Loading favourites…</p></div></section></section>`;
}

function workspace(label, title, description, status, action) {
  return `<section class="workspace"><span class="eyebrow">${label}</span><h1>${title}</h1><p>${description}</p><div class="workspace-panel"><h3>${action}</h3><p>${status}</p><span class="status">COMING SOON / PROVIDER CONNECTION PENDING</span></div></section>`;
}

function currentRoute() { return location.hash.replace('#', '') || 'home'; }

function render() {
  if (!authReady) return;
  const requestedRoute = currentRoute();
  const route = protectedRoutes.has(requestedRoute) && !currentUser ? 'account' : requestedRoute;
  if (route === 'account' && protectedRoutes.has(requestedRoute)) {
    sessionStorage.setItem('vestra-pending-route', requestedRoute);
  }
  app.innerHTML = (views[route] || views.home)();
  app.querySelector(':scope > section')?.classList.add('page-enter');
  if (initialLoader && !initialLoader.classList.contains('is-leaving')) {
    initialLoader.classList.add('is-leaving');
    initialLoader.setAttribute('aria-hidden', 'true');
    initialLoader.addEventListener('animationend', () => initialLoader.remove(), { once: true });
  }
  nav.classList.remove('open');
  menuToggle.setAttribute('aria-expanded', 'false');
  nav.querySelectorAll('a').forEach(link => {
    if (link.getAttribute('href') === `#${route}`) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  updateAccountLink();
  if (route === 'account') setupAccount();
  if (route === 'wardrobe') setupWardrobe();
  if (route === 'try-on') setupTryOn();
  if (route === 'stylist') setupStylist();
  if (route === 'composer') setupComposer();
}

function setupAccount() {
  const form = document.querySelector('#account-form');
  const signOutButton = document.querySelector('#sign-out-button');
  document.querySelectorAll('[data-auth-mode]').forEach(button => {
    button.addEventListener('click', () => {
      authMode = button.dataset.authMode;
      render();
    });
  });
  if (signOutButton) {
    signOutButton.addEventListener('click', async () => {
      signOutButton.disabled = true;
      try {
        await authClient.signOut();
        currentUser = null;
        sessionStorage.removeItem('vestra-pending-route');
        location.hash = '#account';
        render();
      } catch {
        signOutButton.disabled = false;
      }
    });
  }
  if (!form) return;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const status = document.querySelector('#account-status');
    const submit = form.querySelector('button[type="submit"]');
    const restore = beginButtonLoading(submit, authMode === 'signup' ? 'Creating account…' : 'Signing in…');
    status.textContent = authMode === 'signup' ? 'Creating your secure account…' : 'Signing you in…';
    try {
      if (!authClient) throw new Error('Account sign-in is not configured on this preview yet.');
      const values = Object.fromEntries(new FormData(form));
      const result = authMode === 'signup'
        ? await authClient.signUp.email({ name: values.name, email: values.email, password: values.password })
        : await authClient.signIn.email({ email: values.email, password: values.password });
      if (result.error) throw new Error(result.error.message || 'Authentication failed. Please check your details.');
      await readCurrentSession();
      if (!currentUser) {
        status.textContent = 'Check your email to finish verification, then sign in.';
        return;
      }
      const pending = sessionStorage.getItem('vestra-pending-route') || 'home';
      sessionStorage.removeItem('vestra-pending-route');
      location.hash = `#${pending}`;
      render();
    } catch (error) {
      status.textContent = error.message || 'Could not complete account sign-in.';
    } finally {
      restore();
    }
  });
}

function setupStylist() {
  document.querySelector('#stylist-form').addEventListener('submit', requestRecommendations);
  document.querySelector('#regenerate-stylist').addEventListener('click', () => document.querySelector('#stylist-form').requestSubmit());
  loadFavorites();
}

async function requestRecommendations(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const restoreButtons = beginFormSubmission(form, 'Composing looks…');
  if (!restoreButtons) return;
  const regenerate = document.querySelector('#regenerate-stylist');
  const restoreRegenerate = beginButtonLoading(regenerate, 'Composing…');
  const status = document.querySelector('#stylist-status');
  const message = document.querySelector('#stylist-results-message');
  const list = document.querySelector('#outfit-list');
  const loading = document.querySelector('#stylist-loading');
  const loadingMessage = document.querySelector('#stylist-loading-message');
  const loadingMessages = [
    'Reading your selected direction…',
    'Matching pieces from your wardrobe…',
    'Composing considered combinations…',
  ];
  let messageIndex = 0;
  loadingMessage.textContent = loadingMessages[messageIndex];
  loading.classList.remove('hidden');
  status.textContent = 'Composing recommendations from your archive…';
  list.innerHTML = '';
  const messageTimer = window.setInterval(() => {
    messageIndex = (messageIndex + 1) % loadingMessages.length;
    loadingMessage.textContent = loadingMessages[messageIndex];
  }, 1800);
  try {
    const response = await apiFetch('/api/stylist/recommendations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(Object.fromEntries(new FormData(form))) });
    const data = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(data, 'The stylist could not compose a look.'));
    stylistRecommendations = data.recommendations || [];
    message.textContent = data.message;
    renderRecommendations(stylistRecommendations);
    status.textContent = stylistRecommendations.length ? 'Looks composed from your archive.' : 'Your archive needs a few more pieces.';
  } catch (error) { status.textContent = error.message || 'The stylist is unavailable. Please try again.'; message.textContent = 'We could not read your wardrobe right now.'; }
  finally {
    window.clearInterval(messageTimer);
    loading.classList.add('hidden');
    restoreButtons();
    restoreRegenerate();
  }
}

function legacyRenderRecommendations(recommendations) {
  const list = document.querySelector('#outfit-list');
  if (!recommendations.length) { list.innerHTML = '<div class="empty-wardrobe"><span class="eyebrow">Your archive is still becoming</span><h3>Add real pieces to begin.</h3><p>Digital Wardrobe needs a dress or at least one top and one bottom before the stylist can compose a complete look.</p><a class="button" href="#wardrobe">Open Digital Wardrobe ↗</a></div>'; return; }
  list.innerHTML = recommendations.map((recommendation, index) => `<article class="outfit-card"><div class="outfit-card-top"><span class="card-number">LOOK ${String(index + 1).padStart(2, '0')}</span><span class="outfit-score">RULE SCORE ${recommendation.score}</span></div><h3>${escapeHtml(recommendation.title)}</h3><div class="outfit-items">${recommendation.items.map(renderOutfitItem).join('')}</div><p class="outfit-explanation"><span>WHY IT WORKS</span>${escapeHtml(recommendation.explanation)}</p><button class="save-outfit" data-recommendation-index="${index}" type="button">Save favourite ♡</button></article>`).join('');
  list.querySelectorAll('.save-outfit').forEach(button => button.addEventListener('click', () => saveFavorite(Number(button.dataset.recommendationIndex), button)));
}

async function saveFavorite(index, button) {
  const recommendation = stylistRecommendations[index];
  const form = document.querySelector('#stylist-form');
  const preferences = Object.fromEntries(new FormData(form));
  const restoreButton = beginButtonLoading(button, 'Saving…');
  try {
    const response = await apiFetch('/api/stylist/favorites', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...preferences, item_ids: recommendation.item_ids }) });
    const data = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(data, 'Could not save this look.'));
    button.textContent = 'Saved favourite ✓';
    button.removeAttribute('aria-busy');
    await loadFavorites();
  } catch (error) { restoreButton(); button.textContent = error.message || 'Save favourite ♡'; }
  if (button.textContent === 'Saved favourite ✓') {
    restoreButton();
    button.disabled = true;
    button.textContent = 'Saved favourite ✓';
  }
}

async function loadFavorites() {
  const list = document.querySelector('#favorite-list');
  try {
    const response = await apiFetch('/api/stylist/favorites');
    const data = await response.json();
    if (!data.favorites.length) { list.innerHTML = '<p class="status">No saved looks yet. Compose one above to keep it close.</p>'; return; }
    list.innerHTML = data.favorites.map(favorite => `<article class="outfit-card saved-card"><div class="outfit-card-top"><span class="card-number">SAVED LOOK</span><span class="outfit-score">${escapeHtml(favorite.occasion)}</span></div><h3>${escapeHtml(favorite.title)}</h3><div class="outfit-items">${favorite.items.map(renderOutfitItem).join('')}</div><p class="outfit-explanation"><span>WHY IT WORKS</span>${escapeHtml(favorite.explanation)}</p></article>`).join('');
  } catch { list.innerHTML = '<p class="status">Saved looks will appear once the backend is connected.</p>'; }
}

function escapeHtml(value) { return String(value).replace(/[&<>'"]/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[character])); }
function renderOutfitItem(item) { const image = item.image_url && (/^https?:\/\//i.test(item.image_url) || item.image_url.startsWith('/')) ? `<img src="${escapeHtml(item.image_url)}" alt="${escapeHtml(item.name)}" />` : '<span class="no-item-image">Image not added</span>'; return `<div class="outfit-item"><div class="item-image">${image}</div><div><span>${escapeHtml(item.category)}</span><strong>${escapeHtml(item.name)}</strong><small>${escapeHtml(item.color)}</small></div></div>`; }

function setupTryOn() {
  const form = document.querySelector('#try-on-form');
  const outfitContext = sessionStorage.getItem('vestra-tryon-outfit');
  if (outfitContext) {
    try { const outfit = JSON.parse(outfitContext); renderTryOnOutfitContext(form, outfit); sessionStorage.removeItem('vestra-tryon-outfit'); } catch { sessionStorage.removeItem('vestra-tryon-outfit'); }
  }
  const consent = document.querySelector('#try-on-consent');
  const submit = document.querySelector('#try-on-submit');
  const status = document.querySelector('#try-on-status');
  const fields = [document.querySelector('#person-image'), document.querySelector('#garment-image')];
  const updateButton = () => { submit.disabled = form.dataset.submitting === 'true' || !fields.every(field => field.files[0]) || !consent.checked; };
  fields.forEach(field => field.addEventListener('change', () => { showPreview(field); updateButton(); }));
  consent.addEventListener('change', updateButton);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!validateTryOnFiles(fields, status) || !consent.checked) { status.textContent = 'Please add two valid images and confirm adult consent.'; return; }
    await submitTryOn(form, submit, status);
  });
}

function renderTryOnOutfitContext(form, outfit) {
  const items = (Array.isArray(outfit.items) ? outfit.items : []).map(item => typeof item === 'string' ? { name: item, image_url: null } : item);
  const availableItems = items.filter(item => item.image_url);
  const selectedId = outfit.selected_garment_id && availableItems.some(item => item.id === outfit.selected_garment_id) ? outfit.selected_garment_id : (availableItems[0]?.id || '');
  const itemSummary = items.length ? items.map(item => `${escapeHtml(item.name)}${item.image_url ? '' : ' (image missing)'}`).join(' · ') : 'Your saved outfit is ready as context.';
  const picker = items.length > 1 ? `<label class="try-on-garment-picker"><span class="eyebrow">Garment to preview</span><select id="try-on-garment-choice">${items.map(item => `<option value="${escapeHtml(item.id)}" ${item.id === selectedId ? 'selected' : ''} ${item.image_url ? '' : 'disabled'}>${escapeHtml(item.name)}${item.image_url ? '' : ' — image missing'}</option>`).join('')}</select><small>Select one garment, then upload its JPEG or PNG image below. Browser security requires the local image to be chosen here.</small></label>` : '';
  form.insertAdjacentHTML('beforebegin', `<div class="try-on-outfit-context"><span class="eyebrow">Composer selection</span><strong>${escapeHtml(outfit.name || 'Selected outfit')}</strong><p>${itemSummary}</p>${picker}<small>Choose a consenting adult photo and the garment image you want to preview. VESTRA will not create a result without the Clothsy provider.</small></div>`);
  const choice = document.querySelector('#try-on-garment-choice');
  if (choice) choice.addEventListener('change', () => { const selected = items.find(item => String(item.id) === choice.value); const message = document.querySelector('#try-on-status'); if (selected && !selected.image_url) message.textContent = 'This garment has no stored image. Choose another garment or upload its image manually.'; });
}

function validateTryOnFiles(fields, status) {
  for (const field of fields) {
    const file = field.files[0];
    if (!file) return false;
    if (!ALLOWED_IMAGE_TYPES.includes(file.type)) { status.textContent = `${field.name === 'person_image' ? 'Adult photo' : 'Garment image'} must be JPEG or PNG.`; return false; }
    if (file.size > MAX_IMAGE_BYTES) { status.textContent = `${field.name === 'person_image' ? 'Adult photo' : 'Garment image'} must be 4 MB or smaller.`; return false; }
  }
  return true;
}

function showPreview(field) {
  const card = field.closest('.upload-card');
  const preview = card.querySelector('.image-preview');
  const content = card.querySelector('.upload-content');
  const file = field.files[0];
  if (!file) return;
  preview.querySelector('img').src = URL.createObjectURL(file);
  preview.querySelector('.file-name').textContent = file.name;
  preview.classList.remove('hidden');
  content.classList.add('hidden');
}

async function submitTryOn(form, submit, status) {
  const result = document.querySelector('#try-on-result');
  const resultMessage = document.querySelector('#try-on-result-message');
  const resultImage = document.querySelector('#try-on-result-image');
  const resultPlaceholder = document.querySelector('#try-on-result-placeholder');
  const processing = document.querySelector('#try-on-processing');
  if (form.dataset.submitting === 'true') return;
  form.dataset.submitting = 'true';
  submit.disabled = true;
  submit.textContent = 'Creating your look…';
  status.textContent = 'Creating your virtual look with the provider…';
  result.classList.remove('hidden');
  resultPlaceholder.classList.add('hidden');
  processing.classList.remove('hidden');
  resultImage.classList.add('hidden');
  resultImage.removeAttribute('src');
  try {
    const response = await apiFetch('/api/try-on', { method: 'POST', body: new FormData(form) });
    const data = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(data, 'The try-on service could not process this request.'));
    if (typeof data.result_url !== 'string' || !data.result_url.trim()) throw new Error('The try-on service did not return a result image.');
    await new Promise((resolve, reject) => {
      resultImage.onload = resolve;
      resultImage.onerror = () => reject(new Error('The virtual try-on result could not be loaded. Please try again.'));
      resultImage.src = data.result_url;
    });
    resultMessage.textContent = 'Your virtual try-on is ready.';
    processing.classList.add('hidden');
    resultImage.classList.remove('hidden');
    result.classList.remove('hidden');
    status.textContent = 'Try-on complete.';
  } catch (error) {
    processing.classList.add('hidden');
    resultImage.classList.add('hidden');
    resultImage.removeAttribute('src');
    resultPlaceholder.classList.remove('hidden');
    resultMessage.textContent = error.message || 'Something went wrong. Please try again.';
    result.classList.remove('hidden');
    status.textContent = 'We could not complete the try-on.';
  } finally {
    resultImage.onload = null;
    resultImage.onerror = null;
    delete form.dataset.submitting;
    submit.disabled = ![...form.querySelectorAll('input[type="file"]')].every(field => field.files[0]) || !form.querySelector('#try-on-consent').checked;
    submit.textContent = 'Try on garment ↗';
  }
}

async function legacyLoadWardrobe() {
  const status = document.querySelector('#wardrobe-status');
  const list = document.querySelector('#wardrobe-list');
  try { const response = await apiFetch('/api/wardrobe'); const data = await response.json(); list.innerHTML = data.items.length ? data.items.map(item => `<div class="wardrobe-item">${item.image_url ? `<img src="${escapeHtml(item.image_url)}" alt="${escapeHtml(item.name)}" />` : ''}<strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.category)} / ${escapeHtml(item.color)}</span></div>`).join('') : '<div class="status">Your archive is waiting for its first piece.</div>'; status.textContent = `${data.items.length} piece${data.items.length === 1 ? '' : 's'} in your archive`; }
  catch { status.textContent = 'Archive unavailable — start the FastAPI server to connect it.'; }
  document.querySelector('#wardrobe-form').addEventListener('submit', addWardrobeItem);
}

async function legacyAddWardrobeItem(event) { event.preventDefault(); const form = event.currentTarget; const status = document.querySelector('#wardrobe-status'); const payload = Object.fromEntries(new FormData(form)); status.textContent = 'Saving…'; try { const response = await apiFetch('/api/wardrobe', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) }); if (!response.ok) throw new Error(); form.reset(); await legacyLoadWardrobe(); } catch { status.textContent = 'Could not save this piece. Please try again.'; } }

menuToggle.addEventListener('click', () => { const open = nav.classList.toggle('open'); menuToggle.setAttribute('aria-expanded', String(open)); });
nav.addEventListener('click', event => {
  if (event.target.closest('a')) {
    nav.classList.remove('open');
    menuToggle.setAttribute('aria-expanded', 'false');
  }
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('open')) {
    nav.classList.remove('open');
    menuToggle.setAttribute('aria-expanded', 'false');
    menuToggle.focus();
  }
});
window.addEventListener('hashchange', render);

function setupWardrobe() {
  wardrobeCategory = 'all';
  const form = document.querySelector('#wardrobe-form');
  if (!document.querySelector('#wardrobe-tools')) {
    form.insertAdjacentHTML('afterend', '<form id="wardrobe-edit-form" class="wardrobe-editor hidden"><h3>Edit this piece</h3><input name="name" placeholder="Piece name" required maxlength="100" /><select name="category"><option>Outerwear</option><option>Top</option><option>Bottom</option><option>Dress</option><option>Accessory</option><option>Footwear</option></select><input name="color" placeholder="Colour" required maxlength="50" /><input name="image_url" placeholder="Image URL (optional)" maxlength="500" /><div class="wardrobe-editor-actions"><button class="button" type="submit">Save changes</button><button class="button button-secondary" id="cancel-wardrobe-edit" type="button">Cancel</button></div></form><div id="wardrobe-tools" class="wardrobe-tools"><input id="wardrobe-search" type="search" placeholder="Search name, category or colour" aria-label="Search wardrobe" /><div class="category-filters" role="group" aria-label="Filter by category"><button class="filter-button active" data-category="all" type="button">All</button><button class="filter-button" data-category="top" type="button">Tops</button><button class="filter-button" data-category="bottom" type="button">Bottoms</button><button class="filter-button" data-category="dress" type="button">Dresses</button><button class="filter-button" data-category="outerwear" type="button">Outerwear</button><button class="filter-button" data-category="footwear" type="button">Footwear</button><button class="filter-button" data-category="accessory" type="button">Accessories</button></div></div>');
    form.addEventListener('submit', addWardrobeItem);
    document.querySelector('#wardrobe-edit-form').addEventListener('submit', saveWardrobeEdit);
    document.querySelector('#cancel-wardrobe-edit').addEventListener('click', cancelWardrobeEdit);
    document.querySelector('#wardrobe-search').addEventListener('input', renderWardrobe);
    document.querySelectorAll('.filter-button').forEach(button => button.addEventListener('click', () => { wardrobeCategory = button.dataset.category; document.querySelectorAll('.filter-button').forEach(item => item.classList.toggle('active', item === button)); renderWardrobe(); }));
  }
  loadWardrobe();
}

function renderWardrobeImage(item) {
  return item.image_url
    ? `<img src="${escapeHtml(item.image_url)}" alt="${escapeHtml(item.name)}" loading="lazy" />`
    : '<div class="wardrobe-image-placeholder" aria-hidden="true"><span>PIECE / ARCHIVE</span><span>IMAGE NOT ADDED</span></div>';
}

function renderWardrobe() {
  const list = document.querySelector('#wardrobe-list');
  const search = (document.querySelector('#wardrobe-search')?.value || '').trim().toLowerCase();
  const filtered = wardrobeItems.filter(item => {
    const matchesSearch = !search || [item.name, item.category, item.color].some(value => String(value).toLowerCase().includes(search));
    const matchesCategory = wardrobeCategory === 'all' || composerCategoryKey(item.category) === wardrobeCategory;
    return matchesSearch && matchesCategory;
  });
  list.innerHTML = filtered.length
    ? filtered.map(item => `<article class="wardrobe-item">${renderWardrobeImage(item)}<strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(item.category)} / ${escapeHtml(item.color)}</span><div class="wardrobe-item-actions"><button class="edit-wardrobe" data-id="${item.id}" type="button">Edit</button><button class="delete-wardrobe" data-id="${item.id}" type="button">Delete</button></div></article>`).join('')
    : `<div class="empty-wardrobe"><h3>${wardrobeItems.length ? 'No pieces match.' : 'Your archive is waiting for its first piece.'}</h3><p>${wardrobeItems.length ? 'Try another search or category.' : 'Add a garment above to begin.'}</p></div>`;
  list.querySelectorAll('.edit-wardrobe').forEach(button => button.addEventListener('click', () => startWardrobeEdit(Number(button.dataset.id))));
  list.querySelectorAll('.delete-wardrobe').forEach(button => button.addEventListener('click', () => deleteWardrobeItem(Number(button.dataset.id), button)));
}

async function loadWardrobe() { const status = document.querySelector('#wardrobe-status'); try { const response = await apiFetch('/api/wardrobe'); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Could not load your archive.'); wardrobeItems = data.items; renderWardrobe(); status.textContent = data.starter_kit?.created ? 'Your starter closet is ready: 12 sample garments and 4 saved looks are waiting in Composer.' : `${wardrobeItems.length} piece${wardrobeItems.length === 1 ? '' : 's'} in your archive`; } catch (error) { document.querySelector('#wardrobe-list').innerHTML = ''; status.textContent = error.message || 'Archive unavailable'; } }
async function addWardrobeItem(event) { event.preventDefault(); const form = event.currentTarget; const restoreButton = beginFormSubmission(form, 'Saving piece…'); if (!restoreButton) return; const status = document.querySelector('#wardrobe-status'); const payload = Object.fromEntries(new FormData(form)); status.textContent = 'Saving...'; try { const response = await apiFetch('/api/wardrobe', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Could not save this piece.'); form.reset(); status.textContent = 'Piece added.'; await loadWardrobe(); } catch (error) { status.textContent = error.message || 'Could not save this piece.'; } finally { restoreButton(); } }
function startWardrobeEdit(itemId) { const item = wardrobeItems.find(entry => entry.id === itemId); if (!item) return; const form = document.querySelector('#wardrobe-edit-form'); form.dataset.itemId = String(itemId); form.elements.name.value = item.name; form.elements.category.value = item.category; form.elements.color.value = item.color; form.elements.image_url.value = item.image_url || ''; form.classList.remove('hidden'); form.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
function cancelWardrobeEdit() { document.querySelector('#wardrobe-edit-form').classList.add('hidden'); }
async function saveWardrobeEdit(event) { event.preventDefault(); const form = event.currentTarget; const restoreButton = beginFormSubmission(form, 'Saving changes…'); if (!restoreButton) return; const status = document.querySelector('#wardrobe-status'); const payload = Object.fromEntries(new FormData(form)); status.textContent = 'Saving changes...'; try { const response = await apiFetch(`/api/wardrobe/${form.dataset.itemId}`, { method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Could not update this piece.'); cancelWardrobeEdit(); status.textContent = 'Changes saved.'; await loadWardrobe(); } catch (error) { status.textContent = error.message || 'Could not update this piece.'; } finally { restoreButton(); } }
async function deleteWardrobeItem(itemId, button) { const item = wardrobeItems.find(entry => entry.id === itemId); if (!item || !window.confirm(`Delete "${item.name}" from your wardrobe?`)) return; if (button.dataset.loading === 'true') return; const restoreButton = beginButtonLoading(button, 'Removing…'); const status = document.querySelector('#wardrobe-status'); status.textContent = 'Removing...'; try { const response = await apiFetch(`/api/wardrobe/${itemId}`, { method:'DELETE' }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Could not delete this piece.'); status.textContent = 'Piece removed.'; await loadWardrobe(); } catch (error) { status.textContent = error.message || 'Could not delete this piece.'; } finally { restoreButton(); } }

function composerView() {
  return `<section class="workspace composer-page"><span class="eyebrow">05 / Outfit composer</span><h1>Make it<br /><em>yours.</em></h1><p>Four ready-made looks are already saved for you. Start from one, mix the sample pieces or build a new combination with your own garments.</p><div class="composer-layout"><div class="composer-builder"><div class="section-head"><h2>Build<br /><em>your look.</em></h2><p id="composer-status">Loading your wardrobe…</p></div><div id="composer-preferences" class="composer-preferences hidden" aria-live="polite"></div><div id="composer-slots" class="composer-slots"></div><div class="composer-actions"><button class="button" id="composer-reset" type="button">Reset outfit</button><button class="button button-secondary" id="composer-try-on" type="button">Try This Outfit ↗</button></div><form id="composer-save-form" class="composer-save-form"><input name="name" placeholder="Name this outfit" maxlength="100" required /><button class="button" type="submit">Save outfit</button></form></div><aside class="composer-preview"><span class="eyebrow">Live preview</span><div id="composer-preview" class="preview-stack"></div></aside></div><section class="saved-outfits"><div class="section-head"><h2>Saved<br /><em>outfits.</em></h2><p>Return to the looks you have composed.</p></div><div id="saved-outfits-list" class="outfit-grid"><p class="status">Loading saved outfits…</p></div></section></section>`;
}

const composerSlotDefinitions = [
  ['top', 'Top', true], ['bottom', 'Bottom', true], ['dress', 'Dress', false], ['outerwear', 'Outerwear', false], ['footwear', 'Footwear', false], ['accessory', 'Accessory', false],
];

function composerCategoryKey(category) { const value = String(category).trim().toLowerCase(); return ({ tops: 'top', shirts: 'top', blouses: 'top', bottoms: 'bottom', trousers: 'bottom', pants: 'bottom', dresses: 'dress', shoes: 'footwear', accessories: 'accessory', jackets: 'outerwear', coats: 'outerwear' })[value] || value; }
function itemForComposerSlot(slot, item) { return item && composerCategoryKey(item.category) === slot; }
function composerSlotIds() { return Object.fromEntries(Object.entries(composerSlots).map(([slot, item]) => [`${slot}_id`, item ? item.id : null])); }
function composerComplete() { return composerSlots.dress ? !composerSlots.top && !composerSlots.bottom : Boolean(composerSlots.top && composerSlots.bottom); }

async function setupComposer() {
  const composerRoot = document.querySelector('.composer-page');
  if (!composerRoot) return;
  composerEditingId = null;
  composerPreferences = null;
  composerSlots = { top: null, bottom: null, dress: null, outerwear: null, footwear: null, accessory: null };
  const status = composerRoot.querySelector('#composer-status');
  composerRoot.querySelector('#composer-reset').addEventListener('click', resetComposer);
  composerRoot.querySelector('#composer-try-on').addEventListener('click', sendComposerToTryOn);
  composerRoot.querySelector('#composer-save-form').addEventListener('submit', saveComposerOutfit);
  try {
    const response = await apiFetch('/api/wardrobe');
    const data = await response.json();
    if (!composerRoot.isConnected) return;
    if (!response.ok) throw new Error(data.detail || 'Could not load your wardrobe.');
    composerItems = data.items;
    const recommendation = sessionStorage.getItem('vestra-composer-recommendation');
    if (recommendation) {
      const transfer = JSON.parse(recommendation);
      const ids = Array.isArray(transfer) ? transfer : (transfer.item_ids || []);
      composerPreferences = Array.isArray(transfer) ? null : (transfer.preferences || null);
      composerItems.filter(item => ids.includes(item.id)).forEach(item => { const slot = composerCategoryKey(item.category); if (slot in composerSlots && !composerSlots[slot]) composerSlots[slot] = item; });
      sessionStorage.removeItem('vestra-composer-recommendation');
      status.textContent = composerPreferences ? 'Stylist recommendation loaded with your selected direction.' : 'Stylist recommendation loaded. Refine it as you like.';
      renderComposerPreferences();
    } else { status.textContent = data.starter_kit?.created ? 'Your starter closet is loaded. Choose a sample piece to build a look.' : (composerItems.length ? 'Select a dress, or one top and one bottom to begin.' : 'Your wardrobe is empty. Add garments before composing.'); }
    renderComposer();
    await loadSavedOutfits(composerRoot);
  } catch (error) {
    if (!composerRoot.isConnected) return;
    status.textContent = error.message || 'Composer unavailable.';
    composerRoot.querySelector('#composer-slots').innerHTML = '<div class="empty-wardrobe"><h3>We could not read your wardrobe.</h3><p>Connect the backend and try again.</p></div>';
  }
}

function renderComposerPreferences() {
  const context = document.querySelector('#composer-preferences');
  if (!context || !composerPreferences) return;
  const labels = [composerPreferences.occasion, composerPreferences.style_preference, composerPreferences.colour_preference].filter(Boolean).map(value => String(value).replace(/_/g, ' '));
  context.innerHTML = `<span class="eyebrow">Stylist direction preserved</span><strong>${escapeHtml(labels.join(' · '))}</strong><small>You can refine the recommendation without losing the occasion, style or colour direction.</small>`;
  context.classList.remove('hidden');
}

function renderComposer() {
  const slots = document.querySelector('#composer-slots');
  slots.innerHTML = composerSlotDefinitions.map(([slot, label, required]) => { const options = composerItems.filter(item => itemForComposerSlot(slot, item)).map(item => `<option value="${item.id}" ${composerSlots[slot]?.id === item.id ? 'selected' : ''}>${escapeHtml(item.name)} · ${escapeHtml(item.color)}</option>`).join(''); const requirement = slot === 'dress' ? ' / ALTERNATIVE BASE' : (required && !composerSlots.dress ? ' / REQUIRED' : ' / OPTIONAL'); return `<label class="composer-slot"><span>${label}${requirement}</span><select data-composer-slot="${slot}"><option value="">${composerSlots[slot] ? 'Remove selection' : `Select a ${label.toLowerCase()}`}</option>${options}</select></label>`; }).join('');
  slots.querySelectorAll('[data-composer-slot]').forEach(select => select.addEventListener('change', () => { const slot = select.dataset.composerSlot; composerSlots[slot] = composerItems.find(item => item.id === Number(select.value)) || null; if (slot === 'dress' && composerSlots.dress) { composerSlots.top = null; composerSlots.bottom = null; } if ((slot === 'top' || slot === 'bottom') && composerSlots[slot]) composerSlots.dress = null; renderComposer(); }));
  renderComposerPreview();
}

function renderComposerPreview() { const preview = document.querySelector('#composer-preview'); preview.innerHTML = composerSlotDefinitions.map(([slot, label]) => { const item = composerSlots[slot]; const image = item?.image_url ? `<img src="${escapeHtml(item.image_url)}" alt="${escapeHtml(item.name)}" />` : '<div class="preview-placeholder">＋</div>'; const imageNote = item && !item.image_url ? '<small class="missing-image-note">Image not added</small>' : ''; return `<article class="preview-slot ${item ? 'has-item' : ''}">${image}<div><span>${label}</span><strong>${item ? escapeHtml(item.name) : `Choose ${label.toLowerCase()}`}</strong>${imageNote}${item ? `<button class="remove-composer-item" data-slot="${slot}" type="button">Remove</button>` : ''}</div></article>`; }).join(''); preview.querySelectorAll('.remove-composer-item').forEach(button => button.addEventListener('click', () => { composerSlots[button.dataset.slot] = null; renderComposer(); })); }

function resetComposer() { composerEditingId = null; composerSlots = { top: null, bottom: null, dress: null, outerwear: null, footwear: null, accessory: null }; document.querySelector('#composer-save-form').reset(); renderComposer(); document.querySelector('#composer-status').textContent = 'Outfit reset.'; }

async function saveComposerOutfit(event) { event.preventDefault(); const status = document.querySelector('#composer-status'); if (!composerComplete()) { status.textContent = 'Choose a dress, or a top and a bottom, before saving.'; return; } const form = event.currentTarget; const restoreButton = beginFormSubmission(form, 'Saving outfit…'); if (!restoreButton) return; const payload = { name: form.elements.name.value, ...composerSlotIds() }; const method = composerEditingId ? 'PUT' : 'POST'; const path = composerEditingId ? `/api/outfits/${composerEditingId}` : '/api/outfits'; status.textContent = 'Saving outfit…'; try { const response = await apiFetch(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Could not save this outfit.'); composerEditingId = data.outfit.id; status.textContent = 'Outfit saved.'; await loadSavedOutfits(); } catch (error) { status.textContent = error.message || 'Could not save this outfit.'; } finally { restoreButton(); } }

function renderSavedOutfit(outfit) { const items = composerSlotDefinitions.map(([slot, label]) => outfit.slots[slot]?.item ? `<div class="saved-outfit-item"><span>${label}</span><strong>${escapeHtml(outfit.slots[slot].item.name)}</strong></div>` : `<div class="saved-outfit-item missing"><span>${label}</span><strong>${outfit.slots[slot]?.item_id ? 'Garment removed' : 'Not selected'}</strong></div>`).join(''); return `<article class="outfit-card saved-card"><div class="outfit-card-top"><span class="card-number">SAVED OUTFIT</span></div><h3>${escapeHtml(outfit.name)}</h3><div class="saved-outfit-items">${items}</div><div class="saved-outfit-actions"><button class="load-composer-outfit" data-id="${outfit.id}" type="button">Edit outfit</button><button class="try-on-composer-outfit" data-id="${outfit.id}" type="button">Try This Outfit</button><button class="delete-composer-outfit" data-id="${outfit.id}" type="button">Delete</button></div></article>`; }
async function loadSavedOutfits(composerRoot = document.querySelector('.composer-page')) {
  const list = composerRoot?.querySelector('#saved-outfits-list');
  if (!list) return;

  try {
    const response = await apiFetch('/api/outfits');
    const data = await response.json();

    if (!composerRoot.isConnected) return;
    if (!response.ok) throw new Error(apiErrorMessage(data, 'Could not load saved outfits.'));

    list.innerHTML = data.outfits.length
      ? data.outfits.map(renderSavedOutfit).join('')
      : '<p class="status">No saved outfits yet.</p>';

    list.querySelectorAll('.load-composer-outfit').forEach(button => {
      button.addEventListener('click', () => runWithButtonLoading(button, 'Loading…', () => loadComposerOutfit(Number(button.dataset.id))));
    });
    list.querySelectorAll('.try-on-composer-outfit').forEach(button => {
      button.addEventListener('click', () => runWithButtonLoading(button, 'Preparing…', () => transferSavedOutfit(Number(button.dataset.id))));
    });
    list.querySelectorAll('.delete-composer-outfit').forEach(button => {
      button.addEventListener('click', () => runWithButtonLoading(button, 'Deleting…', () => deleteComposerOutfit(Number(button.dataset.id))));
    });
  } catch (error) {
    if (composerRoot.isConnected) {
      list.innerHTML = `<p class="status">${escapeHtml(error.message || 'Saved outfits unavailable.')}</p>`;
    }
  }
}

async function loadComposerOutfit(outfitId) {
  const composerRoot = document.querySelector('.composer-page');
  if (!composerRoot) return;
  const status = composerRoot.querySelector('#composer-status');

  status.textContent = 'Loading the saved outfit…';
  try {
    const response = await apiFetch(`/api/outfits/${outfitId}`);
    const data = await response.json();
    if (!composerRoot.isConnected) return;
    if (!response.ok) throw new Error(apiErrorMessage(data, 'Could not load that outfit.'));

    const outfit = data.outfit;
    const missingSlots = composerSlotDefinitions
      .filter(([slot]) => outfit.slots[slot]?.item_id && !outfit.slots[slot]?.item)
      .map(([, label]) => label.toLowerCase());
    composerEditingId = outfit.id;
    composerPreferences = null;
    composerSlots = Object.fromEntries(
      composerSlotDefinitions.map(([slot]) => [slot, outfit.slots[slot]?.item || null]),
    );
    composerRoot.querySelector('#composer-save-form').elements.name.value = outfit.name;
    renderComposer();
    status.textContent = missingSlots.length
      ? `Saved outfit loaded, but ${missingSlots.join(', ')} ${missingSlots.length === 1 ? 'garment was' : 'garments were'} removed. Choose replacements before saving or trying it on.`
      : 'Saved outfit loaded for editing.';
  } catch (error) {
    if (composerRoot.isConnected) status.textContent = error.message || 'Could not load that outfit.';
  }
}

async function deleteComposerOutfit(outfitId) {
  if (!window.confirm('Delete this saved outfit?')) return;
  const composerRoot = document.querySelector('.composer-page');
  if (!composerRoot) return;
  const status = composerRoot.querySelector('#composer-status');

  status.textContent = 'Deleting saved outfit…';
  try {
    const response = await apiFetch(`/api/outfits/${outfitId}`, { method: 'DELETE' });
    const data = await response.json();
    if (!composerRoot.isConnected) return;
    if (!response.ok) throw new Error(apiErrorMessage(data, 'Could not delete this outfit.'));

    const wasEditingDeletedOutfit = composerEditingId === outfitId;
    if (wasEditingDeletedOutfit) composerEditingId = null;
    status.textContent = wasEditingDeletedOutfit
      ? 'Saved outfit deleted. Current selections will save as a new outfit.'
      : 'Saved outfit deleted.';
    await loadSavedOutfits(composerRoot);
  } catch (error) {
    if (composerRoot.isConnected) status.textContent = error.message || 'Could not delete this outfit.';
  }
}

async function transferSavedOutfit(outfitId) { const status = document.querySelector('#composer-status'); status.textContent = 'Loading the saved outfit…'; try { const response = await apiFetch(`/api/outfits/${outfitId}`); const data = await response.json(); if (!response.ok) throw new Error(apiErrorMessage(data, 'Could not load that saved outfit.')); const outfit = data.outfit; const items = composerSlotDefinitions.map(([slot, label]) => ({ slot, label, record: outfit.slots[slot] })).filter(entry => entry.record?.item).map(entry => ({ id: entry.record.item.id, slot: entry.slot, category: entry.record.item.category, name: entry.record.item.name, color: entry.record.item.color, image_url: entry.record.item.image_url || null })); const missing = composerSlotDefinitions.filter(([slot]) => outfit.slots[slot]?.item_id && !outfit.slots[slot]?.item).map(([, label]) => label.toLowerCase()); const hasBase = Boolean(outfit.slots.dress?.item || (outfit.slots.top?.item && outfit.slots.bottom?.item)); if (!hasBase || missing.length) { status.textContent = missing.length ? `This saved outfit contains removed ${missing.join(', ')}. Reopen it in Composer and replace them first.` : 'This saved outfit is incomplete. Add a dress or a top and a bottom in Composer before trying it on.'; return; } sessionStorage.setItem('vestra-tryon-outfit', JSON.stringify({ id: outfit.id, name: outfit.name, items, selected_garment_id: null })); location.hash = '#try-on'; } catch (error) { status.textContent = error.message || 'Could not prepare this saved outfit for Try-On.'; } }
function sendComposerToTryOn() { if (!composerComplete()) { document.querySelector('#composer-status').textContent = 'Choose a dress, or a top and a bottom, before trying this outfit on.'; return; } const items = Object.entries(composerSlots).filter(([, item]) => item).map(([slot, item]) => ({ id: item.id, slot, category: item.category, name: item.name, color: item.color, image_url: item.image_url || null })); sessionStorage.setItem('vestra-tryon-outfit', JSON.stringify({ name: document.querySelector('#composer-save-form').elements.name.value.trim() || 'Composed outfit', items, selected_garment_id: null })); location.hash = '#try-on'; }

function renderRecommendations(recommendations) { const list = document.querySelector('#outfit-list'); if (!recommendations.length) { legacyRenderRecommendations(recommendations); return; } list.innerHTML = recommendations.map((recommendation, index) => `<article class="outfit-card"><div class="outfit-card-top"><span class="card-number">LOOK ${String(index + 1).padStart(2, '0')}</span><span class="outfit-score">RULE SCORE ${recommendation.score}</span></div><h3>${escapeHtml(recommendation.title)}</h3><div class="outfit-items">${recommendation.items.map(renderOutfitItem).join('')}</div><p class="outfit-explanation"><span>WHY IT WORKS</span>${escapeHtml(recommendation.explanation)}</p><div class="recommendation-actions"><button class="save-outfit" data-recommendation-index="${index}" type="button">Save favourite ♡</button><button class="compose-recommendation" data-recommendation-index="${index}" type="button">Open in Composer</button></div></article>`).join(''); list.querySelectorAll('.save-outfit').forEach(button => button.addEventListener('click', () => saveFavorite(Number(button.dataset.recommendationIndex), button))); list.querySelectorAll('.compose-recommendation').forEach(button => button.addEventListener('click', () => { const form = document.querySelector('#stylist-form'); sessionStorage.setItem('vestra-composer-recommendation', JSON.stringify({ item_ids: recommendations[Number(button.dataset.recommendationIndex)].item_ids, preferences: Object.fromEntries(new FormData(form)) })); location.hash = '#composer'; })); }

async function initializeVestra() {
  await readCurrentSession();
  authReady = true;
  render();
}

window.addEventListener('vestra:auth-updated', () => {
  readCurrentSession().finally(render);
});

initializeVestra();
