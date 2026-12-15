(() => {
  try {
    if (localStorage.getItem("cupertino-theme") === "dark") {
      document.documentElement.setAttribute("data-theme", "dark");
    }
    if (window.innerWidth > 960 && localStorage.getItem("cupertino-sidebar") === "collapsed") {
      document.documentElement.classList.add("sidebar-collapsed");
    }
  } catch {}
})();
