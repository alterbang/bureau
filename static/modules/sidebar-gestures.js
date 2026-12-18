export function isSidebarCloseSwipe(startX, startY, endX, endY) {
  const deltaX = endX - startX;
  const deltaY = endY - startY;
  return deltaX <= -72 && Math.abs(deltaX) > Math.abs(deltaY) * 1.25;
}

export function isSidebarOutsideTap(target, isMobile, sidebarIsOpen, sidebarElement, menuButton) {
  return isMobile && sidebarIsOpen
    && !sidebarElement.contains(target) && !menuButton.contains(target);
}
