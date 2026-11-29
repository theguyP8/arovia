#!/usr/bin/env python3
"""AROVIA v3 upgrade. Run inside the folder that holds index.html, styles.css(.Css), app.js, admin.js:

    python3 upgrade_arovia.py

Backs up every file to <name>.bak, applies all edits in memory first, and writes nothing if any anchor is missing.
Backend contract untouched: same API URL, actions, payload fields, form names and element IDs.
"""
import re, shutil, sys
from pathlib import Path

# ------------------------------------------------------------------ JS: app.js
APP_HELPERS = r'''function sortKey(p) {
  const v = p && p.sortOrder;
  if (v === '' || v == null) return 999;
  const n = Number(v);
  return Number.isFinite(n) ? n : 999;
}

function readCatalogCache() {
  try {
    const v = JSON.parse(localStorage.getItem(AROVIA_CONFIG.catalogCacheKey) || 'null');
    return v && Array.isArray(v.products) ? v.products.filter(p => p && typeof p.id === 'string' && p.sizes && typeof p.sizes === 'object') : [];
  } catch (_) { return []; }
}

function writeCatalogCache(products) {
  try { localStorage.setItem(AROVIA_CONFIG.catalogCacheKey, JSON.stringify({ t: Date.now(), products })); } catch (_) { /* storage may be disabled */ }
}

function refreshIfStale(maxAge) {
  if (document.hidden || Date.now() - store.lastRefresh < maxAge) return;
  refreshCatalog();
}

function closeOnBackdrop(dialog) {
  dialog.addEventListener('click', event => {
    const r = dialog.getBoundingClientRect();
    const outside = event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom;
    if (event.target === dialog && outside) dialog.close();
  });
}

function validatePhone() {
  const input = $('#customerPhone');
  const digits = input.value.replace(/[\s.\-()]/g, '');
  input.setCustomValidity(/^(?:\+|00)?\d{9,15}$/.test(digits) ? '' : 'Entrez un numéro valide, par exemple 06 12 34 56 78.');
}

function bumpCart() {
  const badge = $('#cartCount');
  badge.classList.remove('bump');
  void badge.offsetWidth;
  badge.classList.add('bump');
}

function initEffects() {
  const header = $('.site-header');
  const onScroll = () => header.classList.toggle('is-scrolled', window.scrollY > 8);
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();
}

'''

APP_BUYROW = r'''const buyRow = node('div', 'product-buy-row');
  const pills = node('div', 'size-pills');
  pills.setAttribute('role', 'radiogroup');
  pills.setAttribute('aria-label', 'Format pour ' + product.name);
  const remembered = store.selectedSizes.get(product.id);
  let selected = sizes.some(([size]) => size === remembered) ? remembered : (sizes[0] ? sizes[0][0] : '');
  const pillList = sizes.map(([size, price]) => {
    const pill = node('button', 'size-pill');
    pill.type = 'button';
    pill.setAttribute('role', 'radio');
    pill.append(node('strong', '', size), node('span', '', formatMoney(price)));
    pill.addEventListener('click', () => { selected = size; store.selectedSizes.set(product.id, size); syncPills(); });
    pills.appendChild(pill);
    return [size, pill];
  });
  function syncPills() {
    pillList.forEach(([size, pill]) => {
      const on = size === selected;
      pill.classList.toggle('is-selected', on);
      pill.setAttribute('aria-checked', String(on));
    });
  }
  syncPills();
  buyRow.appendChild(pills);

  const add = node('button', 'add-button');
  add.type = 'button';
  const addLabel = node('span', '', 'Ajouter au panier');
  const addIcon = node('span', '', '+');
  add.append(addLabel, addIcon);
  add.disabled = sizes.length === 0;
  add.addEventListener('click', () => {
    if (!addToCart(product.id, selected)) return;
    add.classList.add('is-added');
    addLabel.textContent = 'Ajouté';
    addIcon.textContent = '✓';
    window.setTimeout(() => { add.classList.remove('is-added'); addLabel.textContent = 'Ajouter au panier'; addIcon.textContent = '+'; }, 1400);
  });
  buyRow.appendChild(add);
  '''

APP_CART_THUMB = r'''const thumb = node('div', 'cart-line-thumb');
  thumb.setAttribute('aria-hidden', 'true');
  if (row.product.imageUrl) {
    const img = node('img');
    img.src = row.product.imageUrl; img.alt = ''; img.loading = 'lazy'; img.decoding = 'async'; img.referrerPolicy = 'no-referrer';
    img.addEventListener('error', () => { img.remove(); thumb.textContent = 'A.'; }, { once: true });
    thumb.appendChild(img);
  } else {
    thumb.textContent = 'A.';
  }'''

APP_BUSY_LABEL = r'''const submitBtn = $('#submitOrderBtn');
  submitBtn.replaceChildren(document.createTextNode(busy ? 'Envoi en cours…' : 'Envoyer ma commande '));
  if (!busy) { const arrow = node('span', '', '↗'); arrow.setAttribute('aria-hidden', 'true'); submitBtn.appendChild(arrow); }'''

APP_CATCH = r'''if (!store.catalogReady) {
      if (!store.catalog.length) { store.catalog = FALLBACK_CATALOG; renderProducts(); }
      showApiStatus('Aperçu du catalogue uniquement : le serveur est indisponible. Les commandes sont temporairement désactivées.', 'error');
      renderCart();
    }'''

APP_TAIL = r'''wireEvents();
initEffects();
$('#customerPhone').addEventListener('input', validatePhone);
store.catalog = readCatalogCache();          // instant paint from cache; orders stay locked until the server confirms
if (store.catalog.length) renderProducts();
renderCart();
refreshCatalog();
document.addEventListener('visibilitychange', () => refreshIfStale(15000));
window.addEventListener('focus', () => refreshIfStale(15000));
window.setInterval(() => refreshIfStale(55000), 60000);
'''

# ------------------------------------------------------------------ JS: admin.js
ADMIN_SORTKEY = r'''
function sortKey(p) {
  const v = p && p.sortOrder;
  if (v === '' || v == null) return 999;
  const n = Number(v);
  return Number.isFinite(n) ? n : 999;
}
'''
ADMIN_BACKDROP = r'''$('#productDialog').addEventListener('click', event => {
    const d = event.currentTarget, r = d.getBoundingClientRect();
    const outside = event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom;
    if (event.target === d && outside) d.close();
  });'''

# ------------------------------------------------------------------ HTML
FAVICON = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='14' fill='%23161513'/%3E%3Ctext x='32' y='44' font-family='Georgia,serif' font-size='36' text-anchor='middle' fill='%23f7f3ee'%3EA%3C/text%3E%3C/svg%3E"
FONT_URL = "https://fonts.googleapis.com/css2?family=Playfair+Display:ital,wght@0,400;0,500;1,400&display=swap"
HTML_HEAD = f'''<title>AROVIA — Parfums en petits formats, livraison au Maroc</title>
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="AROVIA">
  <meta property="og:locale" content="fr_MA">
  <meta property="og:title" content="AROVIA — Small bottles, big scents.">
  <meta property="og:description" content="Des parfums de caractère en formats faciles à emporter. Commandez au Maroc.">
  <meta name="twitter:card" content="summary">
  <link rel="icon" href="{FAVICON}">
  <link rel="preconnect" href="https://script.google.com">
  <link rel="preconnect" href="https://script.googleusercontent.com">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link rel="stylesheet" href="{FONT_URL}" media="print" onload="this.media='all'">
  <noscript><link rel="stylesheet" href="{FONT_URL}"></noscript>
  <script type="application/ld+json">{{"@context":"https://schema.org","@type":"Organization","name":"AROVIA","description":"Parfums de caractère en formats faciles à emporter, livrés au Maroc.","areaServed":"MA"}}</script>'''

SKIP_LINK = '<body class="storefront">\n  <a class="skip-link" href="#top">Aller au contenu</a>'

TRUST = '''<div class="section-shell trust-strip">
      <div class="trust-item"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7h11v9H3zM14 10h4l3 3v3h-7z"/><circle cx="7" cy="17.5" r="1.5"/><circle cx="17" cy="17.5" r="1.5"/></svg><div><strong>Livraison au Maroc</strong><span>Frais et délai confirmés selon votre ville</span></div></div>
      <div class="trust-item"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l8 3v6c0 4.5-3.2 7.7-8 9-4.8-1.3-8-4.5-8-9V6z"/><path d="m9 12 2 2 4-4"/></svg><div><strong>Sans paiement en ligne</strong><span>Vous confirmez la commande avec AROVIA</span></div></div>
      <div class="trust-item"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/></svg><div><strong>Une question ?</strong><span>Écrivez-nous sur WhatsApp</span></div></div>
    </div>
    <section class="catalog-section section-shell" id="collection">'''

SKELETON = '<div class="product-grid" id="productGrid" aria-live="polite">' + \
    '<div class="skel-card" aria-hidden="true"><div class="skel-img"></div><div class="skel-line" style="width:55%"></div><div class="skel-line" style="width:85%"></div><div class="skel-line" style="height:42px;border-radius:999px"></div></div>' * 3 + '</div>'

FAB = '''<a class="wa-fab" href="https://wa.me/212699226164" target="_blank" rel="noopener noreferrer" aria-label="Discuter sur WhatsApp"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h16v11H9l-5 4z"/></svg></a>
  <div class="toast" id="toast"'''

# ------------------------------------------------------------------ CSS (appended)
CSS = r'''

/* ============================================================
   AROVIA v3 — upgrade layer (leave at the end of the file)
   ============================================================ */
:root{--serif:'Playfair Display',Georgia,'Times New Roman',serif;--ease:cubic-bezier(.2,.8,.2,1)}
body{-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
body:has(dialog[open]){overflow:hidden}
.skip-link{position:fixed;left:12px;top:-70px;z-index:2000;padding:10px 16px;border-radius:999px;background:var(--ink);color:#fff;font-size:12px;transition:top .2s}
.skip-link:focus{top:12px}

/* Readability: the old base sizes (8-10px) were too small */
.eyebrow,.filter-button,.footer-links{font-size:11px}
.hero-note,.hero-proof,.catalog-count,.catalog-footnote,.summary-note,.secure-note,.form-disclaimer,.muted-label,.cart-line-meta,.product-price-hint,.remove-button{font-size:12px}
.product-description{font-size:13px;min-height:40px}
.delivery-step p,.story-detail p{font-size:13px}
.form-field label{font-size:11px}
.product-badge,.product-category{font-size:10px}
.announcement{font-size:11px}
.footer-legal{font-size:10px}

/* Header */
.site-header.is-scrolled{background:rgba(247,243,238,.97);box-shadow:0 10px 30px rgba(20,19,17,.06)}
.cart-count.bump{animation:aroviaBump .4s var(--ease)}
@keyframes aroviaBump{40%{transform:scale(1.35)}}

/* Hero: floats use `translate` (compositor) instead of margin-top (layout every frame) */
.hero{min-height:clamp(520px,calc(100svh - 114px),780px)}
.bottle{transform-style:flat;will-change:translate}
.bottle-label{backdrop-filter:none;background:rgba(247,243,238,.84)}
@keyframes aroviaFloatA{0%,100%{translate:0 0}50%{translate:0 -12px}}
@keyframes aroviaFloatB{0%,100%{translate:0 0}50%{translate:0 12px}}

/* Trust strip */
.trust-strip{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));border-block:1px solid var(--line)}
.trust-item{display:flex;align-items:center;gap:14px;padding:20px 22px;color:#5b544d;font-size:12px;line-height:1.4}
.trust-item+.trust-item{border-left:1px solid var(--line)}
.trust-item svg{flex:none;width:24px;height:24px;fill:none;stroke:var(--accent);stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round}
.trust-item strong{display:block;color:var(--ink);font-size:13px;font-weight:700}

/* Loading skeleton */
.skel-card{padding:12px;border:1px solid var(--line);border-radius:var(--radius);background:#fbf8f4}
.skel-img,.skel-line{background:linear-gradient(100deg,#eee7dd 30%,#f8f4ee 50%,#eee7dd 70%);background-size:220% 100%;animation:aroviaShimmer 1.4s linear infinite}
.skel-img{height:360px;border-radius:18px}
.skel-line{height:14px;margin:16px 8px 0;border-radius:7px}
@keyframes aroviaShimmer{to{background-position:-220% 0}}

/* Product cards: staggered entrance (plays on load and on filter), size pills, full-width CTA */
.product-card{animation:aroviaCardIn .5s var(--ease) backwards;animation-delay:calc(var(--i,0)*55ms)}
@keyframes aroviaCardIn{from{opacity:0;transform:translateY(16px)}}
.product-buy-row{grid-template-columns:1fr;gap:10px}
.size-pills{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:8px}
.size-pill{display:flex;flex-direction:column;align-items:center;gap:1px;padding:9px 6px;border:1px solid var(--line);border-radius:14px;background:#fffaf4;cursor:pointer;transition:border-color .2s,background .2s,box-shadow .2s}
.size-pill strong{font-size:12px;font-weight:700}
.size-pill span{color:var(--muted);font-size:11px}
.size-pill:hover{border-color:rgba(20,19,17,.4)}
.size-pill.is-selected{border-color:var(--ink);background:#fff;box-shadow:inset 0 0 0 1px var(--ink)}
.add-button{width:100%;min-height:46px;justify-content:space-between;padding:0 20px;font-size:10px}
.add-button.is-added,.add-button.is-added:hover{border-color:var(--success);background:var(--success);color:#fff}

/* Cart */
.cart-line-thumb{overflow:hidden;background:#fff}
.cart-line-thumb img{display:block;width:100%;height:76px;object-fit:contain;padding:4px}
.qty-button{width:32px;height:32px}

/* Dialogs + floating WhatsApp */
.modal[open]{animation:aroviaModalIn .3s var(--ease)}
@keyframes aroviaModalIn{from{opacity:0;transform:translateY(14px) scale(.985)}}
.toast:not([hidden]){transition:opacity .25s ease,transform .25s ease}
@starting-style{.toast:not([hidden]){opacity:0;transform:translate(-50%,18px)}}
.wa-fab{position:fixed;right:18px;bottom:18px;z-index:60;display:grid;place-items:center;width:54px;height:54px;border-radius:50%;background:#25a855;box-shadow:0 12px 28px rgba(20,19,17,.22);transition:transform .25s var(--ease)}
.wa-fab:hover{transform:translateY(-3px) scale(1.04)}
.wa-fab svg{width:26px;height:26px;fill:none;stroke:#fff;stroke-width:1.8;stroke-linejoin:round}

@media(max-width:700px){
  .trust-strip{grid-template-columns:1fr}
  .trust-item{padding:15px 4px}
  .trust-item+.trust-item{border-left:0;border-top:1px solid var(--line)}
  .skel-img{height:330px}
  /* hamburger sits at the right, after the cart (was glued to the logo) */
  .cart-trigger{order:2}.mobile-menu{order:3}
  /* 16px stops iOS Safari from zooming the page when a field is focused */
  .form-field input,.form-field textarea,.admin-form input,.admin-form textarea,.admin-form select,.login-form input{font-size:16px}
  .wa-fab{right:14px;bottom:14px;width:50px;height:50px}
}
@media(prefers-reduced-motion:reduce){.skel-img,.skel-line,.modal[open],.cart-count.bump{animation:none!important}}
'''

# ------------------------------------------------------------------ patch engine
def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else '.')
    paths = {}
    for want in ('index.html', 'styles.css', 'app.js', 'admin.js'):
        hit = [p for p in root.iterdir() if p.name.lower() == want]
        if not hit:
            sys.exit(f'Missing {want} in {root.resolve()}')
        paths[want] = hit[0]
    src = {k: p.read_text(encoding='utf-8') for k, p in paths.items()}
    if 'AROVIA v3' in src['styles.css']:
        sys.exit('Already upgraded (AROVIA v3 marker found). Nothing to do.')
    errors = []

    def rep(name, old, new, regex=False):
        s = src[name]
        if regex:
            out, n = re.subn(old, lambda m: new, s, count=1, flags=re.S)
        else:
            n, out = s.count(old), s.replace(old, new, 1)
        if n == 0:
            errors.append(f'{name}: anchor not found -> {old[:80]!r}')
        else:
            src[name] = out

    # ---- app.js
    A = 'app.js'
    rep(A, "pendingOrderKey: 'arovia_pending_order_v1'", "pendingOrderKey: 'arovia_pending_order_v1',\n  catalogCacheKey: 'arovia_catalog_v1'")
    rep(A, r"catalogRefreshing: false\s*\};", "catalogRefreshing: false,\n  lastRefresh: 0,\n  rendered: false\n};", True)
    rep(A, "async function apiGet(action) {", APP_HELPERS + "async function apiGet(action) {")
    rep(A, "function renderProducts() {", "function renderProducts() {\n  store.rendered = true;")
    rep(A, ".sort((a, b) => (Number(a.sortOrder) || 999) - (Number(b.sortOrder) || 999));", ".sort((a, b) => sortKey(a) - sortKey(b));")
    rep(A, "products.forEach(product => grid.appendChild(createProductCard(product)));",
        "products.forEach((product, i) => { const card = createProductCard(product); card.style.setProperty('--i', Math.min(i, 8)); grid.appendChild(card); });")
    rep(A, "image.loading = 'lazy';", "image.loading = 'lazy';\n    image.decoding = 'async';")
    rep(A, "const sizes = Object.entries(product.sizes || {}).filter(([, price]) => Number(price) > 0);",
        "const sizes = Object.entries(product.sizes || {}).filter(([, price]) => Number(price) > 0).sort((a, b) => Number(a[1]) - Number(b[1]));")
    s = src[A]
    i, j = s.find("const buyRow = node('div', 'product-buy-row');"), s.find("info.appendChild(buyRow);")
    if i == -1 or j == -1 or j < i:
        errors.append('app.js: product buy-row block not found')
    else:
        src[A] = s[:i] + APP_BUYROW + s[j:]
    rep(A, r"refreshCatalog\(\);\s*return;", "refreshCatalog();\n    return false;", True)
    rep(A, "'Maximum 20 unités par ligne.', 'error'); return; }", "'Maximum 20 unités par ligne.', 'error'); return false; }")
    rep(A, "showToast(product.name + ' ajouté au panier.', 'success');", "showToast(product.name + ' ajouté au panier.', 'success');\n  bumpCart();\n  return true;")
    rep(A, r"const thumb = node\('div', 'cart-line-thumb', 'A\.'\);\s*thumb\.setAttribute\('aria-hidden', 'true'\);", APP_CART_THUMB, True)
    rep(A, "$('#submitOrderBtn').textContent = busy ? 'Envoi en cours…' : 'Envoyer ma commande ↗';", APP_BUSY_LABEL)
    rep(A, "if (!form.reportValidity()) return;", "validatePhone();\n  if (!form.reportValidity()) return;")
    rep(A, r"\$\('#checkoutDialog'\)\.addEventListener\('click', event => \{[^\n]*\n", "closeOnBackdrop($('#checkoutDialog'));\n  ", True)
    rep(A, r"\$\('#receiptDialog'\)\.addEventListener\('click', event => \{[^\n]*\n", "closeOnBackdrop($('#receiptDialog'));\n  ", True)
    rep(A, "store.catalogRefreshing = true;", "store.catalogRefreshing = true;\n  store.lastRefresh = Date.now();")
    rep(A, r"if \(previousCatalog !== updatedCatalog\) \{\s*renderProducts\(\);\s*renderCart\(\);\s*\}",
        "writeCatalogCache(newCatalog);\n    if (!store.rendered || previousCatalog !== updatedCatalog) renderProducts();\n    renderCart();", True)
    rep(A, r"if \(!store\.catalogReady\) \{\s*store\.catalog = FALLBACK_CATALOG;.*?renderProducts\(\);\s*renderCart\(\);\s*\}", APP_CATCH, True)
    s = src[A]
    k = s.rfind('wireEvents();')
    if k == -1:
        errors.append('app.js: boot block not found')
    else:
        src[A] = s[:k] + APP_TAIL

    # ---- admin.js
    D = 'admin.js'
    rep(D, "const $ = selector => document.querySelector(selector);", "const $ = selector => document.querySelector(selector);\n" + ADMIN_SORTKEY)
    rep(D, "(Number(a.sortOrder) || 999) - (Number(b.sortOrder) || 999)", "sortKey(a) - sortKey(b)")
    rep(D, "sortOrder: Number($('#productSortOrder').value) || 999,", "sortOrder: sortKey({ sortOrder: $('#productSortOrder').value }),")
    rep(D, "$('#productSortOrder').value = product ? Number(product.sortOrder) || 999 : 999;", "$('#productSortOrder').value = product ? sortKey(product) : 999;")
    rep(D, "context.fillStyle = '#f8f6f1';", "context.fillStyle = '#ffffff';")
    rep(D, "$('#productDialog').addEventListener('click', event => { if (event.target === $('#productDialog')) $('#productDialog').close(); });", ADMIN_BACKDROP)

    # ---- index.html
    H = 'index.html'
    rep(H, "<title>AROVIA — Small bottles, big scents.</title>", HTML_HEAD)
    rep(H, '<link rel="stylesheet" href="styles.css">', '<link rel="stylesheet" href="styles.css?v=3">')
    rep(H, '<script src="app.js" defer></script>', '<script src="app.js?v=3" defer></script>')
    rep(H, '<body class="storefront">', SKIP_LINK)
    rep(H, '<section class="catalog-section section-shell" id="collection">', TRUST)
    rep(H, '<div class="product-grid" id="productGrid" aria-live="polite"></div>', SKELETON)
    rep(H, '<div class="toast" id="toast"', FAB)

    # ---- styles.css
    src['styles.css'] = src['styles.css'].rstrip() + CSS

    if errors:
        print('NOTHING WAS WRITTEN. Fix these anchors first (your file differs from what I was sent):')
        for e in errors:
            print('  -', e)
        sys.exit(1)

    for name, p in paths.items():
        shutil.copy2(p, str(p) + '.bak')
        p.write_text(src[name], encoding='utf-8')
    print('Done. Backups saved as *.bak')
    if paths['styles.css'].name != 'styles.css':
        print(f"NOTE: rename {paths['styles.css'].name} -> styles.css (case matters on the server): git mv {paths['styles.css'].name} styles.css")


if __name__ == '__main__':
    main()
