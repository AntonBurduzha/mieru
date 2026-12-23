// Runs before the first paint: the class "dark" on <html> when the saved theme, or the
// system's when none is saved, is dark. A file, not an inline script, because of the CSP
(function () {
  var theme = 'system';
  try {
    theme = localStorage.getItem('mieru-theme') || 'system';
  } catch (e) {}
  var dark =
    theme === 'dark' || (theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.classList.toggle('dark', dark);
})();
