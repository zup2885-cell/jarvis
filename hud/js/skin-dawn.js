'use strict';
/* 毒液 · 极简模式 VENOM MINIMAL:
   Only the center liquid symbiote agent + top-right icons & settings modal remain.
   All side panels, header stats/clock/brand, meters, chips, demo buttons, lines and background dots are completely removed. */
SKINS.unshift({ id: 'dawn', name: '晨光', en: 'DAWN LIGHT', bg: 'dawn',
  roles: { pri: '176,214,255', line: '170,200,235', soft: '196,222,250', hi: '240,247,255', deep: '70,120,180', ink: '226,236,248',
    acc: '255,214,150', accl: '255,226,176', acch: '255,188,110', accp: '255,240,214', bg: '5,12,24', pnl: '9,20,38', wbg: '26,18,8',
    ink0: '236,242,250', ink2: '172,190,212', ink3: '108,128,152' },
  core: { warm: [1.0, 0.80, 0.52], cool: [0.70, 0.86, 1.0], neb: [0.9, 1.0, 1.2] }, coreKind: 'voice' });

{
  const st = document.createElement('style');
  st.textContent = `
/* Minimal UI: keep ONLY the original center agent + top-right icons & settings */
#skinBg, .haze, .shade, #labels, #link, #linkPath, #badge, .state-badge,
#voiceMeter, #liveCtl, #listenToggle, #tourBtn, #statsHolo,
.top .brand, .top .clock, .top .motto, .top .stats, .top .sep, .top::before, .top::after,
.body .col.left, .body .col.right, .body .core-hit,
.bottom .left-foot, .bottom .meters-wrap, .bottom .timeline, #chips {
  display: none !important;
  opacity: 0 !important;
  pointer-events: none !important;
}

/* Header keeps ONLY the top-right icons & settings menu */
.hud { pointer-events: none; }
.hud .top {
  background: transparent !important;
  border: 0 !important;
  box-shadow: none !important;
  justify-content: flex-end !important;
  padding: 16px 20px 0 !important;
  pointer-events: none;
}
.hud .top .icons, .hud .top .menu-wrap, #menuPop {
  pointer-events: auto !important;
  opacity: 1 !important;
  visibility: visible !important;
}
.hud .top .icons {
  gap: 8px;
  background: rgba(12, 16, 24, 0.55);
  border: 1px solid rgba(210, 226, 245, 0.12);
  border-radius: 999px;
  padding: 5px 10px;
  backdrop-filter: blur(12px);
  -webkit-backdrop-filter: blur(12px);
}
.hud .top .icon-btn {
  border: 0 !important;
  background: transparent !important;
  border-radius: 50% !important;
  width: 32px !important;
  height: 32px !important;
  color: rgba(230, 238, 250, 0.82) !important;
  transition: background .18s, color .18s;
}
.hud .top .icon-btn:hover {
  background: rgba(210, 226, 245, 0.14) !important;
  color: #fff !important;
}
#menuPop {
  border-radius: 12px !important;
  border: 1px solid rgba(210, 226, 245, 0.16) !important;
  background: rgba(10, 14, 22, 0.94) !important;
  backdrop-filter: blur(14px) !important;
  -webkit-backdrop-filter: blur(14px) !important;
}

/* Bottom: completely empty unless actively showing live speech subtitle or when search icon toggles text input */
.hud .bottom {
  background: transparent !important;
  border: 0 !important;
  justify-content: center !important;
  padding-bottom: 24px !important;
  pointer-events: none;
}
.hud .command, .hud .talk-ui {
  pointer-events: none;
  background: transparent !important;
}
#subtitle {
  font-size: 18px !important;
  letter-spacing: .04em !important;
  text-shadow: 0 2px 16px rgba(0,0,0,.9) !important;
  background: transparent !important;
  border: 0 !important;
}
#subtitle .who, #subtitle .sub-pager, #subtitle .sub-hist { display: none !important; }

/* Hide text input bar by default; show cleanly only when user clicks the top-right search button */
#form.bar-in {
  display: none !important;
  pointer-events: auto !important;
  border-radius: 999px !important;
  border: 1px solid rgba(210, 226, 245, 0.22) !important;
  background: rgba(12, 16, 24, 0.88) !important;
  backdrop-filter: blur(12px) !important;
  width: min(460px, 86vw) !important;
  margin: 10px auto 0 !important;
}
body.show-input #form.bar-in {
  display: flex !important;
}
`;
  document.head.appendChild(st);

  const base = skinBgBuild;
  skinBgBuild = function (kind) {
    if (kind !== 'dawn') return base(kind);
    skinBg.innerHTML = '';
  };

  /* Wire up top-right gear/settings icon & clean up default idle subtitle */
  addEventListener('DOMContentLoaded', () => setTimeout(initMinimalUI, 120));
  setTimeout(initMinimalUI, 250);
  function initMinimalUI() {
    const icons = document.querySelector('.top .icons');
    if (icons && !document.getElementById('btnSettingsGear')) {
      const gear = document.createElement('button');
      gear.type = 'button';
      gear.id = 'btnSettingsGear';
      gear.className = 'icon-btn';
      gear.title = '设置 / 接入大脑';
      gear.setAttribute('aria-label', '设置');
      gear.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3.2"></circle><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path></svg>';
      gear.addEventListener('click', e => {
        e.stopPropagation();
        if (window.liveSend) window.liveSend({ type: 'llm_status' });
        if (window.ONBOARD && window.ONBOARD.open) window.ONBOARD.open();
      });
      const menuWrap = icons.querySelector('.menu-wrap');
      if (menuWrap) icons.insertBefore(gear, menuWrap);
      else icons.appendChild(gear);
    }

    const searchBtn = document.getElementById('btnSearch');
    const cmdInput = document.getElementById('cmd');
    if (searchBtn && !searchBtn._minBound) {
      searchBtn._minBound = true;
      searchBtn.addEventListener('click', () => {
        const on = !document.body.classList.contains('show-input');
        document.body.classList.toggle('show-input', on);
        if (on && cmdInput) setTimeout(() => cmdInput.focus(), 30);
      });
      if (cmdInput) {
        cmdInput.addEventListener('blur', () => { if (!cmdInput.value.trim()) document.body.classList.remove('show-input'); });
        cmdInput.addEventListener('keydown', e => { if (e.key === 'Escape') { cmdInput.value = ''; document.body.classList.remove('show-input'); } });
      }
    }

    /* Clear any canned startup demo line ("直接说 Hey Jarvis，我一直在听。") so the screen starts completely clean */
    const sub = document.getElementById('subtitle');
    if (sub && /Hey Jarvis|我一直在听/.test(sub.textContent || '')) sub.innerHTML = '';
  }
  setInterval(() => {
    const sub = document.getElementById('subtitle');
    if (sub && /Hey Jarvis|我一直在听/.test(sub.textContent || '')) sub.innerHTML = '';
  }, 800);
}
