// Cookie notice: shown on the first visit, the choice is kept for 180 days in the cookie_consent cookie.
// Stage 2: load GA4 only when window.cookieConsent() returns 'all'.
(function () {
  var COOKIE = 'cookie_consent';
  var ALLOWED = ['all', 'necessary'];

  function readConsent() {
    var match = document.cookie.match(/(?:^|;\s*)cookie_consent=([^;]*)/);
    var value = match ? decodeURIComponent(match[1]) : '';
    return ALLOWED.indexOf(value) !== -1 ? value : '';
  }

  function saveConsent(value) {
    if (ALLOWED.indexOf(value) === -1) {
      return;
    }
    document.cookie = COOKIE + '=' + value + '; Max-Age=' + 180 * 24 * 60 * 60 + '; Path=/; SameSite=Lax; Secure';
  }

  window.cookieConsent = readConsent;

  function init() {
    var notice = document.getElementById('cookie-notice');
    if (!notice) {
      return;
    }
    if (!readConsent()) {
      notice.hidden = false;
    }
    var buttons = notice.querySelectorAll('[data-cookie-consent]');
    for (var i = 0; i < buttons.length; i += 1) {
      buttons[i].addEventListener('click', function (event) {
        saveConsent(event.currentTarget.getAttribute('data-cookie-consent'));
        notice.hidden = true;
      });
    }
    var settings = document.getElementById('cookie-settings');
    if (settings) {
      settings.addEventListener('click', function () {
        notice.hidden = false;
      });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
