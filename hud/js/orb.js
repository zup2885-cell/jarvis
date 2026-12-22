'use strict';
/* Desktop orb (added locally): the same HUD page, loaded as orb.html in a see-through, borderless window that floats over
   the desktop. Only the particle core and the subtitle are drawn; everything else on the page is switched off.
   The window itself is shown and hidden by app/window.py when Jarvis is called. */
function orbRender() {
  const keep = scene.getObjectByName('voiceCore'), was = [];
  for (const o of scene.children) if (o !== keep && o.visible) { o.visible = false; was.push(o); }
  renderer.render(scene, camera);
  for (const o of was) o.visible = true;
}
if (window.JV_ORB) {
  const st = document.createElement('style');
  st.textContent = `
html.orb body{background:transparent!important}
html.orb{background:radial-gradient(closest-side,rgba(3,8,18,.86) 0,rgba(3,8,18,.78) 42%,rgba(3,8,18,.35) 62%,transparent 80%)!important}
html.orb body>*:not(#stage):not(.hud){display:none!important}
html.orb #stage{height:100%!important;cursor:default;-webkit-mask-image:radial-gradient(closest-side,#000 62%,transparent 98%);mask-image:radial-gradient(closest-side,#000 62%,transparent 98%)}
html.orb .hud{display:block;padding:0}
html.orb .hud *{visibility:hidden}
html.orb .hud>.bottom,html.orb .command,html.orb .talk-ui{opacity:1!important;filter:none!important;transform:none!important;transition:none!important;display:block!important;position:static!important}
html.orb .subtitle,html.orb .subtitle *{visibility:visible}
html.orb .subtitle{position:fixed!important;left:6%!important;right:6%!important;bottom:14px!important;top:auto!important;width:auto!important;max-width:none!important;transform:none!important;background:none!important;margin:0!important;padding:0!important;text-align:center!important;display:block!important;font-size:17px!important;line-height:1.5;max-height:4.6em;overflow:hidden;
  color:#eef5ff;text-shadow:0 0 3px #000,0 1px 10px rgba(0,0,0,.95),0 0 22px rgba(0,10,30,.9)}
html.orb .subtitle .who,html.orb .sub-pager,html.orb .sub-hist{display:none!important}
`;
  document.head.appendChild(st);
  document.documentElement.classList.add('orb');
  for (const ms of [0, 300, 1500]) setTimeout(() => dispatchEvent(new Event('resize')), ms);      /* the canvas changed size: fit the picture to it */
  setInterval(() => { try { dormHold = false; wakeUI(); } catch (_) {} }, 1500);      /* never the dimmed standby look: the window is simply hidden then */
}
