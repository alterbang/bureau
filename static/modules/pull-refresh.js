export function initializePullRefresh({ window, document, mobileLayout }) {
const pullRefreshHeading = document.getElementById("chatHeaderTitle");
function syncPullRefreshTouchAction() {
  if (pullRefreshHeading) {
    pullRefreshHeading.style.touchAction = mobileLayout.matches ? "pan-x" : "";
  }
}
syncPullRefreshTouchAction();
let pullRefreshStart = null;
let pullRefreshArmed = false;
let pullRefreshAnimation = null;
let pullRefreshTimer = null;
let pullRefreshIndicator = null;
let pullRefreshSpinner = null;

function getPullRefreshIndicator() {
  if (pullRefreshIndicator) return pullRefreshIndicator;
  const indicator = document.createElement("div");
  indicator.setAttribute("aria-hidden", "true");
  Object.assign(indicator.style, {
    position: "fixed",
    zIndex: "10000",
    top: "0",
    left: "50%",
    width: "38px",
    height: "38px",
    display: "grid",
    placeItems: "center",
    border: "1px solid #343b4a",
    borderRadius: "50%",
    background: "#171922",
    color: "#4f9dff",
    opacity: "0",
    visibility: "hidden",
    pointerEvents: "none",
    transform: "translate(-50%, -44px)",
    transition: "opacity 100ms ease",
  });
  const spinner = document.createElement("span");
  Object.assign(spinner.style, {
    width: "20px",
    height: "20px",
    border: "2px solid currentColor",
    borderRightColor: "transparent",
    borderRadius: "50%",
    transform: "rotate(0deg)",
  });
  indicator.appendChild(spinner);
  document.body.appendChild(indicator);
  pullRefreshIndicator = indicator;
  pullRefreshSpinner = spinner;
  return indicator;
}

function resetPullRefresh() {
  if (pullRefreshAnimation) pullRefreshAnimation.cancel();
  if (pullRefreshTimer !== null) window.clearTimeout(pullRefreshTimer);
  pullRefreshAnimation = null;
  pullRefreshTimer = null;
  pullRefreshStart = null;
  pullRefreshArmed = false;
  if (pullRefreshIndicator) {
    pullRefreshIndicator.style.opacity = "0";
    pullRefreshIndicator.style.visibility = "hidden";
    pullRefreshIndicator.style.transform = "translate(-50%, -44px)";
  }
}

pullRefreshHeading?.addEventListener("touchstart", (event) => {
  if (!mobileLayout.matches || event.touches.length !== 1) {
    resetPullRefresh();
    return;
  }
  const touch = event.touches[0];
  pullRefreshStart = { x: touch.clientX, y: touch.clientY };
  pullRefreshArmed = false;
}, { passive: true });

pullRefreshHeading?.addEventListener("touchmove", (event) => {
  if (!pullRefreshStart || !mobileLayout.matches || event.touches.length !== 1) return;
  const touch = event.touches[0];
  const deltaY = touch.clientY - pullRefreshStart.y;
  const deltaX = touch.clientX - pullRefreshStart.x;
  if (deltaY <= 0 || (deltaY < 8 && pullRefreshIndicator)
      || (deltaY <= Math.abs(deltaX) && Math.abs(deltaX) > 12)) {
    resetPullRefresh();
    return;
  }
  if (deltaY < 8 || deltaY <= Math.abs(deltaX)) return;
  event.preventDefault();
  const threshold = (window.visualViewport?.height || window.innerHeight) / 3;
  const progress = Math.min(deltaY / threshold, 1);
  const visibleY = Math.min(pullRefreshStart.y + deltaY, threshold);
  const indicator = getPullRefreshIndicator();
  indicator.style.visibility = "visible";
  indicator.style.opacity = String(Math.min(progress * 2, 1));
  indicator.style.transform = "translate(-50%, " + (visibleY - 19) + "px)";
  pullRefreshSpinner.style.transform = "rotate(" + (progress * 360) + "deg)";
  pullRefreshArmed = deltaY >= threshold;
}, { passive: false });

pullRefreshHeading?.addEventListener("touchend", () => {
  const shouldRefresh = pullRefreshArmed && mobileLayout.matches;
  if (!shouldRefresh) {
    resetPullRefresh();
    return;
  }
  pullRefreshStart = null;
  pullRefreshArmed = false;
  pullRefreshIndicator.style.transform = "translate(-50%, 12px)";
  if (typeof pullRefreshSpinner.animate === "function") {
    pullRefreshAnimation = pullRefreshSpinner.animate(
      [{ transform: "rotate(0deg)" }, { transform: "rotate(360deg)" }],
      { duration: 650, iterations: Infinity },
    );
  }
  pullRefreshTimer = window.setTimeout(() => window.location.reload(), 220);
}, { passive: true });

pullRefreshHeading?.addEventListener("touchcancel", resetPullRefresh, { passive: true });
mobileLayout.addEventListener("change", () => {
  resetPullRefresh();
  syncPullRefreshTouchAction();
});

}
