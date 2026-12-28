"""O que a página carrega para executar: os arquivos do CDN e os scripts dela.

Cada arquivo do CDN vai com o SHA-384 do conteúdo (Subresource Integrity), e cada
script escrito na própria página entra na CSP pela impressão do texto exato, no
lugar de `'unsafe-inline'`. Por isso os scripts ficam aqui, sem nada
interpolado, e nenhum elemento usa `onclick`.

Ao trocar a versão de um arquivo, troque o hash junto:
`curl -sS <url> | openssl dgst -sha384 -binary | openssl base64 -A`.
"""

import base64
import hashlib

BOOTSTRAP_CSS = "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css"
BOOTSTRAP_ICONS = "https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css"
FLAG_ICONS = "https://cdn.jsdelivr.net/npm/flag-icons@7.2.3/css/flag-icons.min.css"
BOOTSTRAP_JS = "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"
JQUERY_JS = "https://cdn.jsdelivr.net/npm/jquery@3.7.1/dist/jquery.min.js"

INTEGRIDADE = {
    BOOTSTRAP_CSS: "sha384-QWTKZyjpPEjISv5WaRU9OFeRpok6YctnYmDr5pNlyT2bRjXh0JMhjY6hW+ALEwIH",
    BOOTSTRAP_ICONS: "sha384-XGjxtQfXaH2tnPFa9x+ruJTuLE3Aa6LhHSWRr1XeTyhezb4abCG4ccI5AkVDxqC+",
    FLAG_ICONS: "sha384-aQuvIWWIbpu/mSqULLDiUveyYiPoJzPKAWjUmGJ+Elm+N/LJhzfZqsutsfw870JS",
    BOOTSTRAP_JS: "sha384-YvpcrYf0tY3lHB60NNkmXc5s9fDVZLESaAA55NDzOxhy9GkcIdslK1eN7N6jIeHz",
    JQUERY_JS: "sha384-1H217gwSVyLSIfaLxHbE7dRb3v4mYCKbpQvzx0cegeju1MVsGrX5xXxAvs/HgeFs",
}


def folha_do_cdn(url: str) -> str:
    return f'<link rel="stylesheet" href="{url}" integrity="{INTEGRIDADE[url]}" crossorigin="anonymous">'


def script_do_cdn(url: str) -> str:
    return f'<script src="{url}" integrity="{INTEGRIDADE[url]}" crossorigin="anonymous"></script>'


# Idioma: guarda a escolha no navegador e atende os links com `data-idioma`.
SCRIPT_DE_IDIOMA = """
  (function() {
    try {
      var salvo = sessionStorage.getItem('rtksync_lang') || localStorage.getItem('rtksync_lang');
      var atual = document.documentElement.lang;
      if (salvo && ['en', 'pt', 'es'].indexOf(salvo) !== -1) {
        document.cookie = 'rtksync_lang=' + encodeURIComponent(salvo) + '; path=/; max-age=31536000; SameSite=Lax';
        if (salvo !== atual && !new URLSearchParams(window.location.search).has('lang')) {
          var u = new URL(window.location.href);
          u.searchParams.set('lang', salvo);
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
    var alvo = e.target && e.target.closest ? e.target.closest('[data-idioma]') : null;
    if (!alvo) return;
    e.preventDefault();
    setRtksyncLang(alvo.getAttribute('data-idioma'));
  });
  """

# Desafio da tela de entrada: marca a opção escolhida.
SCRIPT_DO_DESAFIO = """
        (function() {
          const btns = document.querySelectorAll('.desafio-btn');
          const inputResp = document.getElementById('resposta');
          const feedback = document.getElementById('desafio-feedback');
          const erroBox = document.getElementById('desafio-erro');
          const boxDesafio = document.getElementById('box-desafio');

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
              if (erroBox) erroBox.style.display = 'none';
              if (boxDesafio) {
                boxDesafio.style.borderColor = 'var(--line)';
                boxDesafio.classList.remove('border-danger');
              }
            });
          });

          const form = document.querySelector('form[action="/login"]');
          if (form) {
            form.addEventListener('submit', function(e) {
              if (inputResp && !inputResp.value) {
                e.preventDefault();
                if (erroBox) erroBox.style.display = 'block';
                if (boxDesafio) {
                  boxDesafio.style.borderColor = 'var(--bs-danger)';
                  boxDesafio.classList.add('border-danger');
                }
              }
            });
          }
        })();
        """

# Botões "testar" da configuração do acesso federado.
SCRIPT_DOS_TESTES_DE_SSO = """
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
                    res.textContent = data.mensagem || (data.ok ? 'OK' : res.getAttribute('data-failed'));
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
            bindTest('btnTestarOIDC', 'resTestOIDC', '/api/sso/test-oidc', function() {
              return {
                issuer: (document.getElementById('sso_issuer') || {}).value || '',
                client_id: (document.getElementById('sso_client_id') || {}).value || '',
                base_url: (document.getElementById('sso_base_url') || {}).value || ''
              };
            });
            bindTest('btnTestarSAML', 'resTestSAML', '/api/sso/test-saml', function() {
              return {
                saml_idp_entity_id: (document.getElementById('sso_saml_idp_entity_id') || {}).value || '',
                saml_idp_sso_url: (document.getElementById('sso_saml_idp_sso_url') || {}).value || '',
                saml_idp_cert: (document.getElementById('sso_saml_idp_cert') || {}).value || '',
                base_url: (document.getElementById('sso_base_url') || {}).value || ''
              };
            });
          })();
          """

# Conforto de uso do painel (jQuery).
SCRIPT_DO_PAINEL = """
    // A página é renderizada no servidor; o jQuery só cuida de conforto de uso.
    jQuery(function ($) {
      // Paginacao do historico do agendador, de dez em dez. Ela e feita AQUI, e
      // nao no servidor como nos quatro grids da pagina, por uma razao simples:
      // este conteudo vive dentro de um modal, e virar pagina pelo servidor
      // recarregaria o documento -- o que FECHA o modal. O operador clicaria em
      // "proxima" e a janela sumiria.
      var $ciclos = $('.ciclo-do-historico');
      if ($ciclos.length) {
        var $contagem = $('#historicoContagem');
        var porPagina = parseInt($contagem.data('por-pagina'), 10) || 10;
        var total = parseInt($contagem.data('total'), 10) || $ciclos.length;
        var mostrarPagina = function (n) {
          $ciclos.hide().filter('[data-pagina="' + n + '"]').show();
          $('.pagina-do-historico').closest('.page-item').removeClass('active');
          $('.pagina-do-historico[data-ir-para="' + n + '"]').closest('.page-item').addClass('active');
          var inicio = (n - 1) * porPagina + 1;
          var fim = Math.min(n * porPagina, total);
          // O total e o TOTAL, e nao o tamanho da pagina: e o que responde
          // "quantos ciclos existem" sem obrigar a contar linha na tela.
          $contagem.text(inicio + '-' + fim + ' / ' + total);
        };
        $('.pagina-do-historico').on('click', function () {
          mostrarPagina(parseInt($(this).data('ir-para'), 10));
        });
        mostrarPagina(1);
      }

      $('form[action^="/acoes/"]').not('[action="/acoes/idioma"]').on('submit', function () {
        $(this).find('button[type=submit]')
               .prop('disabled', true)
               .find('i').attr('class', 'bi bi-hourglass-split me-1');
      });

      // O aviso da ultima acao viaja na querystring (POST-Redirect-GET, para o
      // F5 nao repetir a acao). O efeito colateral e que ele fica: a URL guarda
      // o texto, e recarregar traz de volta uma mensagem de algo que ja
      // aconteceu. Assim que a pagina desenha, a querystring e limpa do
      // historico -- sem nova requisicao -- e o aviso some sozinho.
      var $aviso = $('[data-aviso]');
      if ($aviso.length) {
        if (window.history.replaceState) {
          window.history.replaceState({}, document.title, window.location.pathname);
        }
        window.setTimeout(function () {
          $aviso.fadeOut(400, function () { $(this).remove(); });
        }, 6000);
      }
    });
  """


def script_na_pagina(codigo: str) -> str:
    """O elemento com o texto exato que a CSP libera."""
    return f"<script>{codigo}</script>"


def _impressao(codigo: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(codigo.encode("utf-8")).digest()).decode("ascii") + "'"


# O `script-src` da política: os dois arquivos do CDN, e não o CDN inteiro, mais
# os scripts acima.
ORIGENS_DOS_SCRIPTS = " ".join(
    ["'self'", JQUERY_JS, BOOTSTRAP_JS]
    + [_impressao(s) for s in (SCRIPT_DE_IDIOMA, SCRIPT_DO_DESAFIO, SCRIPT_DOS_TESTES_DE_SSO, SCRIPT_DO_PAINEL)]
)
