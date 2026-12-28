"""What the page loads to run: the CDN files and its scripts.

Each CDN file goes with the SHA-384 of its content (Subresource Integrity), and
each script written in the page itself enters the CSP by the digest of its
exact text, in place of `'unsafe-inline'`. That is why the scripts live here,
with nothing interpolated, and no element uses `onclick`.

When changing the version of a file, change the hash with it:
`curl -sS <url> | openssl dgst -sha384 -binary | openssl base64 -A`.
"""

import base64
import hashlib

BOOTSTRAP_CSS = "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css"
BOOTSTRAP_ICONS = "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css"
FLAG_ICONS = "https://cdn.jsdelivr.net/npm/flag-icons@7.2.3/css/flag-icons.min.css"
BOOTSTRAP_JS = "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"
JQUERY_JS = "https://cdn.jsdelivr.net/npm/jquery@3.7.1/dist/jquery.min.js"

INTEGRITY = {
    BOOTSTRAP_CSS: "sha384-QWTKZyjpPEjISv5WaRU9OFeRpok6YctnYmDr5pNlyT2bRjXh0JMhjY6hW+ALEwIH",
    BOOTSTRAP_ICONS: "sha384-XGjxtQfXaH2tnPFa9x+ruJTuLE3Aa6LhHSWRr1XeTyhezb4abCG4ccI5AkVDxqC+",
    FLAG_ICONS: "sha384-aQuvIWWIbpu/mSqULLDiUveyYiPoJzPKAWjUmGJ+Elm+N/LJhzfZqsutsfw870JS",
    BOOTSTRAP_JS: "sha384-YvpcrYf0tY3lHB60NNkmXc5s9fDVZLESaAA55NDzOxhy9GkcIdslK1eN7N6jIeHz",
    JQUERY_JS: "sha384-1H217gwSVyLSIfaLxHbE7dRb3v4mYCKbpQvzx0cegeju1MVsGrX5xXxAvs/HgeFs",
}


def cdn_stylesheet(url: str) -> str:
    return f'<link rel="stylesheet" href="{url}" integrity="{INTEGRITY[url]}" crossorigin="anonymous">'


def cdn_script(url: str) -> str:
    return f'<script src="{url}" integrity="{INTEGRITY[url]}" crossorigin="anonymous"></script>'


# Language: stores the choice in the browser and handles the `data-language` links.
LANGUAGE_SCRIPT = """
  (function() {
    try {
      var saved = sessionStorage.getItem('rtksync_lang') || localStorage.getItem('rtksync_lang');
      var current = document.documentElement.lang;
      if (saved && ['en', 'pt', 'es'].indexOf(saved) !== -1) {
        document.cookie = 'rtksync_lang=' + encodeURIComponent(saved) + '; path=/; max-age=31536000; SameSite=Lax';
        if (saved !== current && !new URLSearchParams(window.location.search).has('lang')) {
          var u = new URL(window.location.href);
          u.searchParams.set('lang', saved);
          window.location.replace(u.toString());
        }
      }
    } catch(e) {}
  })();
  function setRtksyncLang(lang) {
    try {
      sessionStorage.setItem('rtksync_lang', lang);
      localStorage.setItem('rtksync_lang', lang);
      document.cookie = 'rtksync_lang=' + encodeURIComponent(lang) + '; path=/; max-age=31536000; SameSite=Lax';
    } catch(e) {}
    var u = new URL(window.location.href);
    u.searchParams.set('lang', lang);
    window.location.href = u.toString();
  }
  document.addEventListener('click', function(e) {
    var target = e.target && e.target.closest ? e.target.closest('[data-language]') : null;
    if (!target) return;
    e.preventDefault();
    setRtksyncLang(target.getAttribute('data-language'));
  });
  """

# Sign-in screen challenge: marks the chosen option.
CHALLENGE_SCRIPT = """
        (function() {
          const btns = document.querySelectorAll('.challenge-btn');
          const inputResp = document.getElementById('answer');
          const feedback = document.getElementById('challenge-feedback');
          const errorBox = document.getElementById('challenge-error');
          const challengeBox = document.getElementById('challenge-box');

          btns.forEach(btn => {
            btn.addEventListener('click', function() {
              btns.forEach(b => {
                b.classList.remove('btn-primary', 'active', 'border-primary', 'shadow-sm');
                b.classList.add('btn-outline-secondary');
                b.setAttribute('aria-pressed', 'false');
              });
              this.classList.remove('btn-outline-secondary');
              this.classList.add('btn-primary', 'active', 'border-primary', 'shadow-sm');
              this.setAttribute('aria-pressed', 'true');
              const val = this.getAttribute('data-val');
              const title = this.getAttribute('title') || val;
              if (inputResp) inputResp.value = val;
              if (feedback) {
                feedback.innerHTML = '<i class="bi bi-check-circle-fill text-success me-1"></i> ' + title;
                feedback.style.display = 'block';
              }
              if (errorBox) errorBox.style.display = 'none';
              if (challengeBox) {
                challengeBox.style.borderColor = 'var(--line)';
                challengeBox.classList.remove('border-danger');
              }
            });
          });

          const form = document.querySelector('form[action="/login"]');
          if (form) {
            form.addEventListener('submit', function(e) {
              if (inputResp && !inputResp.value) {
                e.preventDefault();
                if (errorBox) errorBox.style.display = 'block';
                if (challengeBox) {
                  challengeBox.style.borderColor = 'var(--bs-danger)';
                  challengeBox.classList.add('border-danger');
                }
              }
            });
          }
        })();
        """

# "Test" buttons of the federated access configuration.
SSO_TEST_SCRIPT = """
          (function() {
            function bindTest(btnId, resId, url, dataFn) {
              var btn = document.getElementById(btnId);
              var res = document.getElementById(resId);
              if (!btn || !res) return;
              btn.addEventListener('click', function() {
                btn.disabled = true;
                res.style.display = 'block';
                res.className = 'alert alert-info py-2 small';
                res.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status"></span>';
                res.appendChild(document.createTextNode(res.getAttribute('data-testing')));
                var req = new XMLHttpRequest();
                req.open('POST', url);
                req.setRequestHeader('Content-Type', 'application/json');
                req.setRequestHeader('Accept', 'application/json');
                req.onload = function() {
                  btn.disabled = false;
                  try {
                    var data = JSON.parse(req.responseText);
                    res.className = data.ok ? 'alert alert-success py-2 small' : 'alert alert-danger py-2 small';
                    res.textContent = data.message || (data.ok ? 'OK' : res.getAttribute('data-failed'));
                  } catch (e) {
                    res.className = 'alert alert-danger py-2 small';
                    res.textContent = res.getAttribute('data-bad-response') + ' ' + req.responseText;
                  }
                };
                req.onerror = function() {
                  btn.disabled = false;
                  res.className = 'alert alert-danger py-2 small';
                  res.textContent = res.getAttribute('data-network-error');
                };
                req.send(JSON.stringify(dataFn()));
              });
            }
            bindTest('btnTestOIDC', 'oidcTestResult', '/api/sso/test-oidc', function() {
              return {
                issuer: (document.getElementById('sso_issuer') || {}).value || '',
                client_id: (document.getElementById('sso_client_id') || {}).value || '',
                base_url: (document.getElementById('sso_base_url') || {}).value || ''
              };
            });
            bindTest('btnTestSAML', 'samlTestResult', '/api/sso/test-saml', function() {
              return {
                saml_idp_entity_id: (document.getElementById('sso_saml_idp_entity_id') || {}).value || '',
                saml_idp_sso_url: (document.getElementById('sso_saml_idp_sso_url') || {}).value || '',
                saml_idp_cert: (document.getElementById('sso_saml_idp_cert') || {}).value || '',
                base_url: (document.getElementById('sso_base_url') || {}).value || ''
              };
            });
          })();
          """

# Dashboard convenience (jQuery).
DASHBOARD_SCRIPT = """
    // The page is rendered on the server; jQuery only handles usability comforts.
    jQuery(function ($) {
      // Pagination of the scheduler history, ten at a time. It is done HERE, and not
      // on the server as in the four grids of the page, for a simple reason: this
      // content lives inside a modal, and turning pages on the server would reload
      // the document -- which CLOSES the modal. The operator would click "next" and
      // the window would vanish.
      var $cycles = $('.history-cycle');
      if ($cycles.length) {
        var $count = $('#historyCount');
        var perPage = parseInt($count.data('per-page'), 10) || 10;
        var total = parseInt($count.data('total'), 10) || $cycles.length;
        var showPage = function (n) {
          $cycles.hide().filter('[data-page="' + n + '"]').show();
          $('.history-page').closest('.page-item').removeClass('active');
          $('.history-page[data-goto="' + n + '"]').closest('.page-item').addClass('active');
          var start = (n - 1) * perPage + 1;
          var end = Math.min(n * perPage, total);
          // The total is the TOTAL, not the page size: it is what answers "how many
          // cycles are there" without making anyone count lines on the screen.
          $count.text(start + '-' + end + ' / ' + total);
        };
        $('.history-page').on('click', function () {
          showPage(parseInt($(this).data('goto'), 10));
        });
        showPage(1);
      }

      $('form[action^="/actions/"]').not('[action="/actions/language"]').on('submit', function () {
        $(this).find('button[type=submit]')
               .prop('disabled', true)
               .find('i').attr('class', 'bi bi-hourglass-split me-1');
      });

      // The notice of the last action travels in the query string (POST-Redirect-GET,
      // so that F5 does not repeat the action). The side effect is that it stays: the
      // URL keeps the text, and reloading brings back a message about something that
      // already happened. As soon as the page draws, the query string is cleared from
      // the history -- with no new request -- and the notice disappears on its own.
      var $notice = $('[data-notice]');
      if ($notice.length) {
        if (window.history.replaceState) {
          window.history.replaceState({}, document.title, window.location.pathname);
        }
        window.setTimeout(function () {
          $notice.fadeOut(400, function () { $(this).remove(); });
        }, 6000);
      }
    });
  """


def inline_script(code: str) -> str:
    """The element with the exact text the CSP allows."""
    return f"<script>{code}</script>"


def _fingerprint(code: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(code.encode("utf-8")).digest()).decode("ascii") + "'"


# The `script-src` of the policy: the two CDN files, not the whole CDN, plus
# the scripts above.
SCRIPT_SOURCES = " ".join(
    ["'self'", JQUERY_JS, BOOTSTRAP_JS]
    + [_fingerprint(s) for s in (LANGUAGE_SCRIPT, CHALLENGE_SCRIPT, SSO_TEST_SCRIPT, DASHBOARD_SCRIPT)]
)
