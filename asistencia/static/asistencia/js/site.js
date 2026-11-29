(function () {
  var shell = document.getElementById('appShell');
  if (!shell) return;

  var toggleBtn = document.getElementById('sidebarToggle');
  var backdrop = document.querySelector('.sidebar-backdrop');
  var STORAGE_KEY = 'sidebarCollapsed';

  function isMobile() {
    return window.innerWidth <= 860;
  }

  function applyStoredState() {
    if (isMobile()) return;
    var collapsed = window.localStorage.getItem(STORAGE_KEY) === '1';
    shell.classList.toggle('collapsed', collapsed);
  }

  applyStoredState();

  if (toggleBtn) {
    toggleBtn.addEventListener('click', function () {
      if (isMobile()) {
        shell.classList.toggle('sidebar-open');
      } else {
        shell.classList.toggle('collapsed');
        window.localStorage.setItem(
          STORAGE_KEY,
          shell.classList.contains('collapsed') ? '1' : '0'
        );
      }
    });
  }

  if (backdrop) {
    backdrop.addEventListener('click', function () {
      shell.classList.remove('sidebar-open');
    });
  }

  window.addEventListener('resize', function () {
    shell.classList.remove('sidebar-open');
    applyStoredState();
  });

  // Cierra automáticamente los mensajes flash tras unos segundos
  document.querySelectorAll('.flash').forEach(function (el) {
    setTimeout(function () {
      el.style.transition = 'opacity .4s ease';
      el.style.opacity = '0';
      setTimeout(function () { el.remove(); }, 400);
    }, 4000);
  });
})();
