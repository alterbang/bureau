import { createBureauDialog } from "./modules/bureau-dialog.js";
import { createModelControls } from "./modules/model-controls.js";
import { createMcpSettings } from "./modules/mcp-settings.js";
import { initializeDirectlineSettings } from "./modules/directline-settings.js";
import { initializePullRefresh } from "./modules/pull-refresh.js";
import { createStatistics } from "./modules/statistics.js";
import { createThemeSettings } from "./modules/theme-settings.js";
import { createAttachments } from "./modules/attachments.js";
import { loadChatRewindPoints as fetchChatRewindPoints } from "./modules/rewind-points.js";
import { createModelCatalog, modelStorageKey as providerModelStorageKey } from "./modules/model-catalog.js";
import { createSettingsIndex } from "./modules/settings-index.js";
import { createProviderSettings, providerDisplayName as displayProviderName } from "./modules/provider-settings.js";
import { initializePermissionMode } from "./modules/permission-mode.js";
import { createChatCommand } from "./modules/chat-command.js";
import { createInspector } from "./modules/inspector.js";
import { createChatStatus } from "./modules/chat-status.js";
import { createJobGuidance } from "./modules/job-guidance.js";
import { renderMarkdown as renderMarkdownModule } from "./modules/markdown.js";
import { createJobConnectionStatus, createJobEventCursor, openJobEventStream } from "./modules/job-events.js";
import { renderJobImages as renderJobImagesModule } from "./modules/job-images.js";
import { createJobActivityElement, showActivity, showActivityName, toolActivityName } from "./modules/tool-activity.js";
import { initializeLanguageSettings } from "./modules/language-settings.js";
import {
  bindHeaderPopover, initializeBureauLogo, initializeChatVisibility,
  renderChatHeaderTitle as renderChatHeaderTitleModule,
} from "./modules/chat-header.js";
import { isSidebarCloseSwipe, isSidebarOutsideTap } from "./modules/sidebar-gestures.js";
import { createSidebarResize } from "./modules/sidebar-resize.js";
import { createLogSettings } from "./modules/log-settings.js";
import { createGithubSettings } from "./modules/github-settings.js";
import { createRootAccess } from "./modules/root-access.js";
import { initializeServiceRestart } from "./modules/service-restart.js";
import { createChatTransferSettings } from "./modules/chat-transfer-settings.js";
import { createServiceTaskSettings } from "./modules/service-task-settings.js";
import { createJobController } from "./modules/job-controller.js";
import { createProviderStatus } from "./modules/provider-status.js";
import { createServiceUpdates } from "./modules/service-updates.js";
import { createPushNotifications } from "./modules/push-notifications.js";
import { createChatPermissions } from "./modules/chat-permissions.js";
import { createChatActions, installChatActionsScroll } from "./modules/chat-actions.js";
import { createChatList, restoreChatListView } from "./modules/chat-list.js";
import { createChatListLoader } from "./modules/chat-list-loader.js";
import { createDirectoryPicker, createEnsureCwdChat, directoryName, isDirectoryPickerCommand } from "./modules/directory-picker.js";
import { createChatTransferActions } from "./modules/chat-transfer-actions.js";
import { showChatNotice } from "./modules/chat-notice.js";
import { createSkillsSettings } from "./modules/skills-settings.js";
import { createMessageRenderer } from "./modules/message-renderer.js";
import { createMessageActions } from "./modules/message-actions.js";
import { createChatHistoryRenderer } from "./modules/chat-history.js";
import { createRewindDialog } from "./modules/rewind-dialog.js";
import { createClaudeToggleSetting } from "./modules/claude-toggle-settings.js";
import { createScheduledTasks } from "./modules/scheduled-tasks.js";
import { createPromptSuggestion } from "./modules/prompt-suggestion.js";
import { createSlashSuggestions } from "./modules/slash-suggestions.js";
import { createMcpHelpers } from "./modules/mcp-helpers.js";
import { createChatBusyState, getCurrentChatJob, isChatBusy } from "./modules/chat-busy.js";
import { createJobInteractions } from "./modules/job-interactions.js";
import { createJobProgressRenderer } from "./modules/job-progress.js";
import { createJobState } from "./modules/job-state.js";
import { createChatSubmit } from "./modules/chat-submit.js";
import { createChatSearch } from "./modules/chat-search.js";
import { initializeGuidedTour } from "./modules/guided-tour.js";

const messagesEl = document.getElementById("messages");
const chatHeaderTitle = document.getElementById("chatHeaderTitle");
const basePageTitle = document.title;
const chatHeaderActionsBtn = document.getElementById("chatHeaderActionsBtn");
const chatHeaderActionsPanel = document.getElementById("chatHeaderActionsPanel");
const visibilityBtn = document.getElementById("visibilityBtn");
const visibilityPanel = document.getElementById("visibilityPanel");
const form = document.getElementById("chatForm");
const input = document.getElementById("input");
const badgeStartBtn = document.getElementById("badgeStartBtn");
const sendBtn = document.getElementById("sendBtn");
const sendBtnLabel = document.getElementById("sendBtnLabel");
const steerBtn = document.getElementById("steerBtn");
const abortBtn = document.getElementById("abortBtn");
const abortBtnLabel = document.getElementById("abortBtnLabel");
const interactionChoicesEl = document.getElementById("interactionChoices");
const newChatBtn = document.getElementById("newChatBtn");
const settingsBtn = document.getElementById("settingsBtn");
const settingsView = document.getElementById("settingsView");
document.getElementById("settingsHttpsUrl").textContent = window.location.origin;
const directoryPicker = document.getElementById("directoryPicker");
const directoryPickerCurrent = document.getElementById("directoryPickerCurrent");
const directoryPickerRoots = document.getElementById("directoryPickerRoots");
const directoryPickerParent = document.getElementById("directoryPickerParent");
const directoryPickerList = document.getElementById("directoryPickerList");
const directoryPickerStatus = document.getElementById("directoryPickerStatus");
const directoryPickerSelect = document.getElementById("directoryPickerSelect");
const directoryPickerCancel = document.getElementById("directoryPickerCancel");
const rewindDialog = document.getElementById("rewindDialog");
const rewindPrompt = document.getElementById("rewindPrompt");
const rewindWarning = document.getElementById("rewindWarning");
const rewindFilesMode = document.getElementById("rewindFilesMode");
const rewindFilePreview = document.getElementById("rewindFilePreview");
const rewindStatus = document.getElementById("rewindStatus");
const rewindApply = document.getElementById("rewindApply");
const rewindVerify = document.getElementById("rewindVerify");
const rewindCancel = document.getElementById("rewindCancel");
const chatView = document.getElementById("chatView");
const searchView = document.getElementById("searchView");
const searchBtn = document.getElementById("searchBtn");
const scheduleView = document.getElementById("scheduleView");
const scheduleBtn = document.getElementById("scheduleBtn");
// Views opened from the sidebar that cover the chat.
const sidebarViews = { get hidden() { return searchView.hidden && scheduleView.hidden; } };
const logoutBtn = document.getElementById("logoutBtn");
const chatListEl = document.getElementById("chatList");
const chatListViewOptions = document.querySelectorAll("[data-chat-list-view]");
const sidebar = document.getElementById("sidebar");
const sidebarWidthIndicator = document.getElementById("sidebarWidthIndicator");
const menuBtn = document.getElementById("menuBtn");
const tourDialog = document.getElementById("tourDialog");
const modelSelect = document.getElementById("modelSelect");
const reasoningSettings = document.getElementById("reasoningSettings");
const reasoningSelect = document.getElementById("reasoningSelect");
const providerSelect = document.getElementById("providerSelect");
let providerDefinitions = new Map();
let providerAliases = new Map();
const chatUsageEl = document.getElementById("chatUsage");
const permissionModeSelects = document.querySelectorAll("[data-permission-mode]");
const attachmentBtn = document.getElementById("attachmentBtn");
const attachmentPicker = document.getElementById("attachmentPicker");
const attachmentInput = document.getElementById("attachmentInput");
const attachmentDropzone = document.getElementById("attachmentDropzone");
const attachmentPreviews = document.getElementById("attachmentPreviews");
const chatNotice = document.getElementById("chatNotice");
const mcpConfigList = document.getElementById("mcpConfigList");
const skillsList = document.getElementById("skillsList");
const slashSuggestions = document.getElementById("slashSuggestions");
const slashBtn = document.getElementById("slashBtn");
const pushNotificationToggle = document.getElementById("pushNotificationToggle");
const pushNotificationTest = document.getElementById("pushNotificationTest");
const pushNotificationStatus = document.getElementById("pushNotificationStatus");
const statisticsMonth = document.getElementById("statisticsMonth");
const statisticsChart = document.getElementById("statisticsChart");
const statisticsDaysTable = document.getElementById("statisticsDaysBody");
const statisticsModelsTable = document.getElementById("statisticsModelsBody");
const statisticsSessionsTable = document.getElementById("statisticsSessionsBody");
const statisticsPricesTable = document.getElementById("statisticsPricesBody");
const sessionStatisticsDetails = document.getElementById("sessionStatisticsDetails");
const inspectorBtn = document.getElementById("inspectorBtn");
const inspectorPanel = document.getElementById("inspectorPanel");
const inspectorWidthIndicator = document.getElementById("inspectorWidthIndicator");
const inspectorRepoContent = document.getElementById("inspectorRepoContent");
const inspectorToolsContent = document.getElementById("inspectorToolsContent");
const inspectorQueueContent = document.getElementById("inspectorQueueContent");

let currentChatId = null;
let currentChatProvider = null;
let chatListView = "folders";
let listedChats = [];
let chatListRequest = 0;
let chatListLoad = null;
let pendingChatId = null;
let pendingChatProvider = "copilot";
let attachedFiles = [];
let busy = false;
let mcpServers = [];
let pendingPlan = false;
const activeJobs = new Map();
const chatQueues = new Map();
const jobControllers = new Map();
const jobEventWaiters = new Map();
const terminalJobResults = new Map();
const staleChats = new Set();
const jobReconciliations = new Map();
const jobEventVersions = new WeakMap();
const completedJobIds = new Set();
const completedJobOrder = [];
let jobEventStream = null;
const acceptJobEvent = createJobEventCursor();
const interactionSubmissions = new Set();
const abortSubmissions = new Set();
let lastPermissionMode = "agent";
let permissionModeSaving = false;
let permissionModeSavingChatId = null;
let chatOpenRequest = 0;
const chatModes = new Map();
const chatUsages = new Map();
const transientClaudeUsage = new Map();
const chatContexts = new Map();
const chatBranches = new Map();
const chatBranchDirty = new Map();
const chatGitStatuses = new Map();
const chatCwdNames = new Map();
const chatsInBureauDirectory = new Map();
const chatPlans = new Map();
const chatModels = new Map();
const chatAutoTiers = new Map();
const chatReasoningEfforts = new Map();
const chatProviders = new Map();
const chatHistoricalTools = new Map();

function rememberTransientClaudeUsage(chatId, data) {
  if (!providerSupports(data.provider, "transient_usage")) return;
  const cached = transientClaudeUsage.get(chatId) || { messages: new Map(), total: null };
  if (typeof data.message_uuid === "string" && data.message_usage) {
    cached.messages.set(data.message_uuid, data.message_usage);
  }
  cached.total = data.usage || null;
  transientClaudeUsage.set(chatId, cached);
}

function clearTransientClaudeUsage(chatId) {
  transientClaudeUsage.delete(chatId);
  if (providerSupports(chatProviders.get(chatId), "transient_usage")) {
    chatUsages.set(chatId, null);
  }
}

const mobileLayout = window.matchMedia("(max-width: 700px)");
const inspectorDesktopLayout = window.matchMedia("(min-width: 901px)");
initializePullRefresh({ window, document, mobileLayout });
const SIDEBAR_WIDTH_STORAGE_KEY = "copilot-sidebar-width";
const INSPECTOR_WIDTH_STORAGE_KEY = "bureau-inspector-width";
chatListView = restoreChatListView({ localStorage, showNotice, window });
const notificationChatId = new URLSearchParams(window.location.search).get("chat");
if (notificationChatId && /^[a-zA-Z0-9_-]{1,128}$/.test(notificationChatId)) {
  sessionStorage.setItem("copilot-notification-chat", notificationChatId);
}
localStorage.removeItem("copilot-auto-model-responses");

const { setInspectorOpen, loadInspectorGitStatus, renderInspector } = createInspector({
  state: {
    get currentChatId() { return currentChatId; },
    get pendingChatId() { return pendingChatId; },
  },
  inspectorBtn, inspectorPanel, inspectorRepoContent, inspectorToolsContent,
  inspectorQueueContent, chatGitStatuses, chatCwdNames, chatBranches, chatBranchDirty,
  chatHistoricalTools, chatQueues, currentChatJob, window, document, localStorage,
  jsonRequest, showNotice,
});

initializeBureauLogo(document);
initializeChatVisibility({
  document, messagesEl, localStorage, showNotice, i18n: window.bureauI18n,
});

const settingsIndex = createSettingsIndex({
  document, window, ResizeObserver,
  onPageShown: (page) => { if (page === "usage") showStatistics(); },
});
const settingsSummary = (page, part = 0) => (text) => settingsIndex.setSummary(page, text, part);

const { syncPushNotificationSettings } = createPushNotifications({
  window, navigator, localStorage, Notification: window.Notification,
  pushNotificationToggle, pushNotificationTest, pushNotificationStatus, jsonRequest,
  onSummary: settingsSummary("notifications"),
});

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.addEventListener("message", (event) => {
    if (event.data?.type === "open-chat"
      && typeof event.data.chatId === "string"
      && /^[a-zA-Z0-9_-]{1,128}$/.test(event.data.chatId)) {
      sessionStorage.setItem("copilot-notification-chat", event.data.chatId);
      openChat(event.data.chatId, true);
    }
  });
}

function showNotice(message, success = false, pending = false) {
  showChatNotice(chatNotice, message, success, pending);
}
document.getElementById("chatNoticeClose").addEventListener("click", () => showNotice(""));

// The branch error belongs to one chat: it must not outlive a switch to another.
let branchNotice = "";
function clearBranchNotice() {
  if (branchNotice && chatNotice.textContent === branchNotice) showNotice("");
  branchNotice = "";
}

function setInBureauDirectory(chatId, value) {
  chatsInBureauDirectory.set(chatId, value);
  updateChatBusyState();
  void loadChatBranch(chatId);
}

function syncChatFeatures() {
  if (pendingPlan && currentChatId
    && !messagesEl.querySelector(".plan-actions")) {
    const planMessage = messagesEl.querySelector(".pending-plan-message");
    if (planMessage) attachPlanActions(planMessage);
  }
  loadMcpServers();
  loadSkills();
  updateSlashSuggestions();
}

function syncSidebarWithViewport() {
  if (mobileLayout.matches) {
    sidebar.style.removeProperty("width");
    sidebar.classList.add("hidden");
  } else {
    sidebar.classList.remove("hidden");
    restoreSidebarWidth();
  }
}

const { restoreSidebarWidth, syncInspectorWidth, cancelSidebarResize } = createSidebarResize({
  sidebar, inspectorPanel, sidebarWidthIndicator, inspectorWidthIndicator,
  mobileLayout, inspectorDesktopLayout, localStorage, window, ResizeObserver,
  showNotice, i18n: window.bureauI18n, sidebarKey: SIDEBAR_WIDTH_STORAGE_KEY,
  inspectorKey: INSPECTOR_WIDTH_STORAGE_KEY,
});

document.addEventListener("pointerdown", (event) => {
  if (tourDialog.open) return;
  if (isSidebarOutsideTap(
    event.target,
    mobileLayout.matches,
    !sidebar.classList.contains("hidden"),
    sidebar,
    menuBtn,
  )) {
    sidebar.classList.add("hidden");
  }
});

let sidebarTouchStart = null;
sidebar.addEventListener("touchstart", (event) => {
  if (!mobileLayout.matches || sidebar.classList.contains("hidden")
    || event.touches.length !== 1) {
    sidebarTouchStart = null;
    return;
  }
  const touch = event.touches[0];
  sidebarTouchStart = { x: touch.clientX, y: touch.clientY };
}, { passive: true });
sidebar.addEventListener("touchend", (event) => {
  if (!sidebarTouchStart || !mobileLayout.matches || event.changedTouches.length !== 1) {
    sidebarTouchStart = null;
    return;
  }
  const start = sidebarTouchStart;
  sidebarTouchStart = null;
  const touch = event.changedTouches[0];
  if (isSidebarCloseSwipe(start.x, start.y, touch.clientX, touch.clientY)) {
    sidebar.classList.add("hidden");
  }
}, { passive: true });
sidebar.addEventListener("touchcancel", () => {
  sidebarTouchStart = null;
}, { passive: true });

function syncAppHeight() {
  const viewport = window.visualViewport;
  // Browser bars take less than this; scale leaves pinch zoom out.
  const keyboardOpen = mobileLayout.matches && viewport
    && document.documentElement.clientHeight - viewport.height * viewport.scale > 150;
  document.documentElement.toggleAttribute("data-keyboard-open", Boolean(keyboardOpen));
  if (mobileLayout.matches && viewport && viewport.height > 0) {
    document.documentElement.style.setProperty("--app-height", `${viewport.height}px`);
  } else {
    document.documentElement.style.removeProperty("--app-height");
  }
}

syncSidebarWithViewport();
syncInspectorWidth();
syncAppHeight();
mobileLayout.addEventListener("change", syncSidebarWithViewport);
inspectorDesktopLayout.addEventListener("change", syncInspectorWidth);
mobileLayout.addEventListener("change", cancelSidebarResize);
inspectorDesktopLayout.addEventListener("change", cancelSidebarResize);
mobileLayout.addEventListener("change", syncAppHeight);
window.visualViewport?.addEventListener("resize", syncAppHeight);
window.addEventListener("resize", syncAppHeight);

const AUTO_TIER_STORAGE_KEY = "copilot-auto-tier";
const REASONING_EFFORT_STORAGE_KEY = "copilot-reasoning-effort";
const FUSION_HIGH_SELECTION = "fusion-high";
let autoTierCatalog = null;
let modelCatalogMetadata = {};
const providerCommands = new Map();
let modelCatalogProvider = null;
let modelCatalogReadyProvider = null;
let reasoningCatalogAvailable = false;
let autoTierLoadError = null;
let modelUpdating = false;
let reasoningUpdating = false;

const {
  isCopilotProvider, autoTiersAvailable, reasoningControlsAvailable,
  fusionHighTierId, modelForSelection, tierForSelection, modelSelectionForChat,
  setModelControls, syncReasoningControls, loadAutoTiers,
} = createModelControls({
  state: {
    get autoTierCatalog() { return autoTierCatalog; }, set autoTierCatalog(value) { autoTierCatalog = value; },
    get modelCatalogMetadata() { return modelCatalogMetadata; },
    get modelCatalogProvider() { return modelCatalogProvider; },
    get reasoningCatalogAvailable() { return reasoningCatalogAvailable; },
    get autoTierLoadError() { return autoTierLoadError; }, set autoTierLoadError(value) { autoTierLoadError = value; },
    get modelUpdating() { return modelUpdating; }, set modelUpdating(value) { modelUpdating = value; },
    get reasoningUpdating() { return reasoningUpdating; }, set reasoningUpdating(value) { reasoningUpdating = value; },
    get currentChatId() { return currentChatId; },
  },
  providerSupports, activeChatProvider, modelStorageKey, jsonRequest,
  loadChatList: (...args) => loadChatList(...args),
  document, window, fetch, readApiResponse, showNotice, localStorage, Option,
  modelSelect, reasoningSelect, reasoningSettings, chatModels, chatAutoTiers,
  chatReasoningEfforts, AUTO_TIER_STORAGE_KEY, REASONING_EFFORT_STORAGE_KEY,
  FUSION_HIGH_SELECTION,
});

function activeChatProvider() {
  return currentChatId
    ? chatProviders.get(currentChatId) || "copilot"
    : pendingChatProvider;
}

function providerDefinition(provider = activeChatProvider()) {
  return providerDefinitions.get(providerAliases.get(provider) || provider) || null;
}

function providerSupports(provider, capability) {
  return Boolean(providerDefinition(provider)?.capabilities?.includes(capability));
}

function providerDisplayName(provider) {
  return displayProviderName(provider, providerDefinition);
}

// Each provider has its own catalog and default model.
function modelStorageKey(provider = activeChatProvider()) {
  return providerModelStorageKey(provider, providerDefinition);
}

function savedProviderModel(provider = activeChatProvider()) {
  return localStorage.getItem(modelStorageKey(provider)) || "auto";
}

const savedModel = savedProviderModel("copilot");
setModelControls(savedModel, false);
localStorage.setItem("copilot-model", modelSelect.value);
const { loadModels } = createModelCatalog({
  state: {
    get modelCatalogProvider() { return modelCatalogProvider; }, set modelCatalogProvider(value) { modelCatalogProvider = value; },
    get modelCatalogMetadata() { return modelCatalogMetadata; }, set modelCatalogMetadata(value) { modelCatalogMetadata = value; },
    get modelCatalogReadyProvider() { return modelCatalogReadyProvider; }, set modelCatalogReadyProvider(value) { modelCatalogReadyProvider = value; },
    get reasoningCatalogAvailable() { return reasoningCatalogAvailable; }, set reasoningCatalogAvailable(value) { reasoningCatalogAvailable = value; },
    get currentChatId() { return currentChatId; }, get autoTierCatalog() { return autoTierCatalog; },
    get autoTierLoadError() { return autoTierLoadError; },
  },
  activeChatProvider, jsonRequest, window, providerDisplayName, isCopilotProvider,
  loadAutoTiers, savedProviderModel, chatModels, chatAutoTiers, localStorage,
  AUTO_TIER_STORAGE_KEY, modelSelect, autoTiersAvailable, Option, fusionHighTierId,
  FUSION_HIGH_SELECTION, providerDefinition, modelSelectionForChat, setModelControls,
  syncReasoningControls, showNotice,
  setProviderCommands: (provider, commands) => {
    providerCommands.set(provider, commands);
    updateSlashSuggestions();
  },
});
const { renderColorThemes, loadThemeSettings } = createThemeSettings({
  document, window, fetch, showNotice, FileReader, onSummary: settingsSummary("appearance"),
});
renderColorThemes();

function setSearchVisible(visible) {
  searchView.hidden = !visible;
  searchBtn.classList.toggle("active", visible);
  searchBtn.setAttribute("aria-expanded", String(visible));
}

function setScheduleVisible(visible) {
  scheduleView.hidden = !visible;
  scheduleBtn.classList.toggle("active", visible);
  scheduleBtn.setAttribute("aria-expanded", String(visible));
}

function showScheduleView() {
  showSettings(false);
  chatOpenRequest += 1;
  chatView.hidden = true;
  setScheduleVisible(true);
  renderChatHeaderTitle();
  sidebar.classList.add("hidden");
}

function showSearchView() {
  showSettings(false);
  chatOpenRequest += 1;
  chatView.hidden = true;
  setSearchVisible(true);
  renderChatHeaderTitle();
  sidebar.classList.add("hidden");
}

function showSettings(open, focusComposer = true) {
  if (open) chatOpenRequest += 1;
  setSearchVisible(false);
  setScheduleVisible(false);
  settingsView.hidden = !open;
  chatView.hidden = open;
  renderChatHeaderTitle();
  settingsBtn.classList.toggle("active", open);
  settingsBtn.setAttribute("aria-expanded", String(open));
  if (open) {
    sidebar.classList.add("hidden");
    settingsIndex.show();
    document.getElementById("settingsTitle").focus();
    loadClaudeSettings();
    claudeToggles.forEach((setting) => setting.load());
    loadCodexSettings();
    loadVersions();
    loadLogSettings();
    loadGithubSettings();
    void loadRootAccess(true);
    loadChatTransferSettings();
    loadProviderSettings();
    void loadMcpStatus(currentChatId);
    syncPushNotificationSettings();
  } else if (focusComposer) {
    input.focus();
  }
}

const { openStatistics, showStatistics, loadUsageSummary } = createStatistics({
  document, window, fetch, providerDefinition, providerDisplayName,
  getProviders: () => [...providerDefinitions.values()],
  isProviderAvailable: (provider) => Boolean(providerAvailability?.[provider]),
  getListedChats: () => listedChats,
  statisticsMonth, statisticsChart, statisticsDaysTable, statisticsModelsTable,
  statisticsSessionsTable, statisticsPricesTable, sessionStatisticsDetails,
  onSummary: settingsSummary("usage"),
});

// Leaving Settings or Search keeps the chat as it was, unless a job ended while it was hidden.
function closeSettings() {
  showSettings(false);
  const chatId = currentChatId;
  if (chatId && staleChats.delete(chatId)) {
    refreshChatMessages(chatId).catch((error) => showNotice(error.message));
  }
  refreshUnreadChats();
}

settingsBtn.addEventListener("click", () => {
  if (settingsView.hidden) showSettings(true);
  else closeSettings();
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || event.defaultPrevented || event.repeat) return;
  // An open dialog or popover consumes Escape first.
  if (document.querySelector("dialog[open], :popover-open")) return;
  if (!settingsView.hidden || !sidebarViews.hidden) closeSettings();
  else return;
  event.preventDefault();
});

const { loadGithubSettings } = createGithubSettings({ document, window, jsonRequest });

const { loadChatTransferSettings } = createChatTransferSettings({
  document, window, jsonRequest, onSummary: settingsSummary("access"),
});

const { loadLogSettings } = createLogSettings({ document, window, fetch, readApiResponse });

const { loadAutonameSettings } = createServiceTaskSettings({
  document, window, fetch, readApiResponse, Option, onSummary: settingsSummary("git"),
});
loadAutonameSettings();

initializeDirectlineSettings({ document, window, fetch, readApiResponse });

const { loadClaudeSettings, loadCodexSettings, loadVersions } = createProviderStatus({
  document, window, fetch, readApiResponse,
});

const claudeToggles = [["claudeBrowser", "browser"], ["claudeSuggestions", "suggestions"]]
  .map(([id, path]) => createClaudeToggleSetting({
    window, jsonRequest, url: `/api/claude/${path}`,
    toggle: document.getElementById(`${id}Toggle`), status: document.getElementById(`${id}Status`),
  }));

const { isServiceRestarting } = initializeServiceRestart({
  document, window, fetch, readApiResponse, showNotice,
  getNotice: () => chatNotice.textContent,
  isBusy: () => busy || activeJobs.size > 0,
});

const { loadRootAccess, runRootCommand, isRootAccessAvailable } = createRootAccess({
  document, window, jsonRequest, showNotice,
});

const { selectedPermissions, syncPermissions } = createChatPermissions({
  permissionModeSelects, setLastPermissionMode: (mode) => { lastPermissionMode = mode; },
});

let providerToggles = [];
const providersSettingsStatus = document.getElementById("providersSettingsStatus");
const claudeTurnSettings = document.getElementById("claudeTurnSettings");
let providerAvailability = null;
let configuredProviders = null;
let providerSettingsBusy = false;
const { defaultProviderMode, setProviderControls, setModeSelection, loadProviderCatalog,
  syncProviderAvailability, loadProviderSettings } = createProviderSettings({
  state: {
    get providerToggles() { return providerToggles; }, set providerToggles(value) { providerToggles = value; },
    get providerAvailability() { return providerAvailability; }, set providerAvailability(value) { providerAvailability = value; },
    get configuredProviders() { return configuredProviders; }, set configuredProviders(value) { configuredProviders = value; },
    get providerSettingsBusy() { return providerSettingsBusy; }, set providerSettingsBusy(value) { providerSettingsBusy = value; },
    get providerDefinitions() { return providerDefinitions; }, set providerDefinitions(value) { providerDefinitions = value; },
    get providerAliases() { return providerAliases; }, set providerAliases(value) { providerAliases = value; },
    get currentChatId() { return currentChatId; },
    get pendingChatId() { return pendingChatId; },
    get pendingChatProvider() { return pendingChatProvider; }, set pendingChatProvider(value) { pendingChatProvider = value; },
    get lastPermissionMode() { return lastPermissionMode; },
    get permissionModeSaving() { return permissionModeSaving; },
    get modelCatalogReadyProvider() { return modelCatalogReadyProvider; },
    get modelCatalogProvider() { return modelCatalogProvider; },
    get attachedFiles() { return attachedFiles; }, set attachedFiles(value) { attachedFiles = value; },
  },
  document, window, Option, providerDefinition, providerDisplayName, providerSupports,
  providerSelect, newChatBtn, permissionModeSelects, modelSelect, reasoningSettings,
  claudeTurnSettings,
  attachmentBtn, attachmentPicker, renderAttachmentPreviews: () => renderAttachmentPreviews(), loadModels,
  openStatistics: (...args) => openStatistics(...args),
  updateChatBusyState: () => updateChatBusyState(), providersSettingsStatus, jsonRequest, showNotice,
  onSummary: (text) => {
    settingsIndex.setSummary("agents", text);
    if (!settingsView.hidden) void loadUsageSummary();
  },
});

let claudeTurnSettingsRequest = 0;
async function loadClaudeTurnSettings(chatId) {
  if (!providerSupports(chatProviders.get(chatId) || currentChatProvider, "turn_settings")) return;
  const requestId = ++claudeTurnSettingsRequest;
  const saveButton = document.querySelector("#claudeTurnSettingsForm button[type=submit]");
  saveButton.disabled = true;
  document.getElementById("claudeMaxBudget").value = "";
  document.getElementById("claudeMaxTurns").value = "";
  document.getElementById("claudeFallbackModel").value = "";
  document.getElementById("claudeAddDirs").value = "";
  try {
    const data = await jsonRequest(`/api/chats/${chatId}/turn-settings`, "GET");
    if (requestId !== claudeTurnSettingsRequest
      || (chatId !== currentChatId && chatId !== pendingChatId)) return;
    document.getElementById("claudeMaxBudget").value = data.settings.max_budget_usd ?? "";
    document.getElementById("claudeMaxTurns").value = data.settings.max_turns ?? "";
    document.getElementById("claudeFallbackModel").value = data.settings.fallback_model || "";
    document.getElementById("claudeAddDirs").value = (data.settings.add_dirs || []).join("\n");
  } catch (error) {
    if (requestId === claudeTurnSettingsRequest
      && (chatId === currentChatId || chatId === pendingChatId)) showNotice(error.message);
  } finally {
    if (requestId === claudeTurnSettingsRequest) saveButton.disabled = false;
  }
}

document.getElementById("claudeTurnSettingsForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const chatId = currentChatId || pendingChatId;
  if (!chatId) return;
  const budgetValue = document.getElementById("claudeMaxBudget").value;
  const turnsValue = document.getElementById("claudeMaxTurns").value;
  const saveButton = event.currentTarget.querySelector("button[type=submit]");
  saveButton.disabled = true;
  try {
    await jsonRequest(`/api/chats/${chatId}/turn-settings`, "PUT", {
      max_budget_usd: budgetValue ? Number(budgetValue) : null,
      max_turns: turnsValue ? Number(turnsValue) : null,
      fallback_model: document.getElementById("claudeFallbackModel").value.trim() || null,
      add_dirs: document.getElementById("claudeAddDirs").value
        .split(/\r?\n/).map((directory) => directory.trim()).filter(Boolean),
    });
  } catch (error) {
    showNotice(error.message);
  } finally {
    saveButton.disabled = false;
  }
});

async function createNewChat(provider, mode, cwd = null, worktree = false) {
  chatOpenRequest += 1;
  storeVisibleJobState();
  // La chat aperta indica al server la directory da ereditare.
  const sourceChatId = currentChatId || pendingChatId;
  try {
    const res = await fetch("/api/new-chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
      body: JSON.stringify({
        provider, ...(worktree ? { worktree } : {}),
        ...(cwd ? { cwd } : sourceChatId ? { source_chat_id: sourceChatId } : {}),
      }),
    });
    const data = await readApiResponse(res);
    if (!res.ok) {
      showNotice(data.error || window.bureauI18n.t("chat.create.failed"));
      const activeProvider = currentChatId
        ? chatProviders.get(currentChatId) || "copilot"
        : pendingChatProvider;
      setModeSelection(activeProvider, lastPermissionMode);
      setProviderControls(activeProvider);
      return false;
    }
    if (!data.chat_id) {
      showNotice(window.bureauI18n.t("chat.error.missingId"));
      return false;
    }
    clearSelectedFolder();
    pendingChatId = data.chat_id;
    pendingChatProvider = provider;
    currentChatProvider = provider;
    chatProviders.set(data.chat_id, provider);
    chatCwdNames.set(data.chat_id, directoryName(data.cwd));
    chatsInBureauDirectory.set(data.chat_id, data.in_bureau);
    if (currentChatId) clearTransientClaudeUsage(currentChatId);
    currentChatId = null;
    renderChatHeaderTitle();
    sessionStorage.removeItem("copilot-current-chat");
    setProviderControls(provider);
    void loadClaudeTurnSettings(data.chat_id);
    setModeSelection(provider, mode);
    if (providerSupports(provider, "permissions")) {
      syncPermissions(permissionModeSelects[0].value);
      chatModes.set(data.chat_id, lastPermissionMode);
    }
    setModelControls(savedProviderModel(provider), false, isCopilotProvider(provider) ? undefined : "");
    showSettings(false);
    pendingPlan = false;
    renderMcpServers();
    renderChatUsage();
    if (typeof loadInspectorGitStatus === "function" && !inspectorPanel.hidden) void loadInspectorGitStatus();
    updateChatBusyState();
    messagesEl.replaceChildren();
    sidebar.classList.add("hidden");
    await loadChatList();
    syncChatFeatures();
    showNotice("");
    if (pendingChatId === data.chat_id && providerSupports(provider, "working_directory")) {
      void loadChatBranch(data.chat_id);
    }
    return true;
  } catch (error) {
    showNotice(error.message);
    const activeProvider = currentChatId
      ? chatProviders.get(currentChatId) || "copilot"
      : pendingChatProvider;
    setModeSelection(activeProvider, lastPermissionMode);
    setProviderControls(activeProvider);
    return false;
  }
}

initializePermissionMode({
  state: {
    get currentChatId() { return currentChatId; },
    get pendingChatId() { return pendingChatId; },
    get pendingChatProvider() { return pendingChatProvider; },
    get lastPermissionMode() { return lastPermissionMode; },
    get chatListRequest() { return chatListRequest; },
    set chatListRequest(value) { chatListRequest = value; },
    set permissionModeSaving(value) { permissionModeSaving = value; },
    set permissionModeSavingChatId(value) { permissionModeSavingChatId = value; },
  },
  permissionModeSelects, providerSelect, chatProviders, chatModes, selectedPermissions,
  providerSupports, syncPermissions, updateChatBusyState: () => updateChatBusyState(),
  jsonRequest, showNotice,
});

providerSelect.addEventListener("change", async () => {
  const provider = providerSelect.value;
  syncProviderAvailability();
  const activeProvider = currentChatId
    ? chatProviders.get(currentChatId) || "copilot"
    : pendingChatProvider;
  if (provider === activeProvider) return;
  await createNewChat(provider, defaultProviderMode(provider));
});

async function jsonRequest(url, method, body) {
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
    body: JSON.stringify(body),
  });
  if (res.status === 401) {
    window.location.href = "/login.html";
    throw new Error(window.bureauI18n.t("app.auth.unauthenticated"));
  }
  const data = await readApiResponse(res);
  if (!res.ok) {
    throw new Error(data.error || window.bureauI18n.t(
      "error.http", { status: res.status },
    ));
  }
  return data;
}

const bureauDialog = createBureauDialog({ window, document });
window.bureauDialog = bureauDialog;

const { openDirectoryPicker } = createDirectoryPicker({
  window, document, fetch, readApiResponse, showNotice, providerSupports, providerDisplayName,
  providerSelect, getCurrentChatId: () => currentChatId, getPendingChatId: () => pendingChatId,
  getCurrentChatProvider: () => currentChatProvider, getPendingChatProvider: () => pendingChatProvider,
  directoryPicker, directoryPickerSelect, directoryPickerCancel, directoryPickerStatus,
  directoryPickerCurrent, directoryPickerRoots, directoryPickerParent, directoryPickerList,
  copyChat: (...args) => copyChat(...args), jsonRequest, chatCwdNames, directoryName, setInBureauDirectory,
  renderChatUsage: () => renderChatUsage(), refreshInspector: () => {
    if (typeof loadInspectorGitStatus === "function" && !inspectorPanel.hidden) void loadInspectorGitStatus();
  },
  startChatInDirectory: (directory) => createNewChat(
    activeChatProvider(), permissionModeSelects[0].value, directory,
  ),
});

async function readApiResponse(response) {
  const body = await response.text();
  try {
    return body ? JSON.parse(body) : {};
  } catch (_error) {
    return {
      error: window.bureauI18n.t("error.invalidResponse", {
        status: response.status,
      }),
    };
  }
}

function renderMarkdown(text) {
  return renderMarkdownModule(text, window.location.href, window.bureauI18n.t("chat.action.copy"));
}

messagesEl.addEventListener("click", async (event) => {
  const button = event.target.closest(".code-copy");
  if (!button) return;
  const code = button.closest("pre").querySelector("code");
  try {
    await navigator.clipboard.writeText(code.textContent);
  } catch {
    window.getSelection().selectAllChildren(code);
    showNotice(window.bureauI18n.t("chat.code.copyFailed"));
    return;
  }
  showNotice(window.bureauI18n.t("chat.code.copied"), true);
});

const { attachReceivedMessageActions } = createMessageActions({ window, document, messagesEl, input, showNotice });
const { addMessage, displayUserMessage, setThinkingMessage, restoreThinkingState, formatChatUsage } = createMessageRenderer({
  window, document, messagesEl, renderMarkdown, attachReceivedMessageActions,
  showChatRewindDialog: (...args) => showChatRewindDialog(...args),
});

function formatChatTimestamp(timestamp) {
  const date = timestamp ? new Date(timestamp) : null;
  if (!date || Number.isNaN(date.getTime())) return null;
  return date.toLocaleString(window.bureauI18n.language, {
    day: "2-digit",
    month: "2-digit",
    year: date.getFullYear() === new Date().getFullYear() ? undefined : "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).replace(",", "");
}

const { renderChatUsage, renderChatQueue, loadUsageStatus } = createChatStatus({
  document, window, chatUsageEl, messagesEl, chatCwdNames, chatBranches,
  chatBranchDirty, chatUsages, chatContexts, chatQueues, formatChatUsage,
  getCurrentChatId: () => currentChatId, getPendingChatId: () => pendingChatId,
  renderInspector: () => renderInspector(), jsonRequest,
  loadChatQueue: (...args) => loadChatQueue(...args),
  loadChatList: (...args) => loadChatList(...args), showNotice, chatProviders, providerSupports,
  beginSuggestionSync: (...args) => beginSuggestionSync(...args), startWorktreeChat,
  openDirectoryPicker: () => openDirectoryPicker(),
});

async function loadChatBranch(chatId) {
  chatBranches.delete(chatId);
  renderChatUsage();
  if (typeof loadInspectorGitStatus === "function" && !inspectorPanel.hidden) void loadInspectorGitStatus();
  try {
    const result = await jsonRequest("/api/command", "POST", {
      command: "/git branch",
      chat_id: chatId,
    });
    if ((currentChatId || pendingChatId) !== chatId) return;
    clearBranchNotice();
    chatBranches.set(chatId, result.branch || null);
    chatBranchDirty.set(chatId, result.dirty === true);
    chatCwdNames.set(chatId, result.cwd_name || null);
    renderChatUsage();
  } catch (error) {
    if ((currentChatId || pendingChatId) === chatId) {
      chatBranches.delete(chatId);
      chatBranchDirty.delete(chatId);
      chatCwdNames.delete(chatId);
      renderChatUsage();
      branchNotice = window.bureauI18n.t("inspector.git.branchUnavailable", {
        error: error.message,
      });
      showNotice(branchNotice);
    }
  }
}

const { autoResize, renderAttachmentPreviews } = createAttachments({
  state: {
    get attachedFiles() { return attachedFiles; },
    set attachedFiles(value) { attachedFiles = value; },
  },
  input, document, window, URL, File, Event,
  attachmentPreviews, attachmentInput, attachmentBtn, attachmentPicker, attachmentDropzone,
});

const { updateSlashSuggestions, isNativeSkill } = createSlashSuggestions({
  window, input, slashSuggestions, slashBtn, document, autoResize, canUseMcpMentions: () => canUseMcpMentions(),
  getMcpServers: () => mcpServers, getCurrentChatId: () => currentChatId,
  getCurrentChatProvider: () => currentChatProvider, getPendingChatId: () => pendingChatId,
  getCurrentChatMetadata: () => listedChats.find((chat) => chat.id === currentChatId)?.native_metadata || {},
  getProviderCommands: (provider) => providerCommands.get(provider),
  getPendingChatProvider: () => pendingChatProvider, providerSelect, providerSupports, providerDefinition,
  jsonRequest, showNotice, isRootAccessAvailable,
});

const ensureCwdChat = createEnsureCwdChat({
  getCurrentChatId: () => currentChatId, getPendingChatId: () => pendingChatId,
  providerSelect, providerSupports, showNotice, window, providerDisplayName, createNewChat,
  permissionModeSelects, getLastPermissionMode: () => lastPermissionMode,
});

const { canUseMcpMentions, parseMcpConfig, selectedMcpServerIds, extractMcpMentions } = createMcpHelpers({
  window, getMcpServers: () => mcpServers, getCurrentChatId: () => currentChatId,
  getPendingChatProvider: () => pendingChatProvider, chatProviders, providerSupports, permissionModeSelects,
});

const { renderMcpServers, loadMcpServers, loadMcpStatus } = createMcpSettings({
  state: {
    get mcpServers() { return mcpServers; }, set mcpServers(value) { mcpServers = value; },
    get currentChatId() { return currentChatId; },
    get currentChatProvider() { return currentChatProvider; },
    mcpLiveStatus: new Map(), mcpLiveLoading: false, mcpLiveError: null,
    mcpLiveRequest: 0,
  },
  document, window, fetch, mcpConfigList, parseMcpConfig, jsonRequest,
  readApiResponse, showNotice, updateSlashSuggestions, providerSupports,
  onSummary: settingsSummary("tools"),
});

const { loadSkills } = createSkillsSettings({
  document, window, skillsList, fetch, readApiResponse, jsonRequest, showNotice,
  onSummary: settingsSummary("tools", 1),
});

const {
  adoptRunningJob, persistActiveJobs, rememberJob, clearJob: clearJobState, restorePendingJob,
} = createJobState({
  window, sessionStorage, activeJobs, chatContexts, terminalJobResults, staleChats,
  getCurrentChatId: () => currentChatId, getPendingChatId: () => pendingChatId,
  settingsView, searchView: sidebarViews, renderJobProgress: (job) => renderJobProgress(job),
  removeJobProgress: (job) => removeJobProgress(job), updateChatBusyState: () => updateChatBusyState(),
  renderChatUsage, reconcileJob: (job) => reconcileJob(job), waitForJob: (job) => waitForJob(job),
  loadChatList: (...args) => loadChatList(...args), openChat, showNotice,
});

const { loadChatList, syncChatRevision } = createChatListLoader({
  fetch, window, readApiResponse, showNotice,
  nextChatListRequest: () => ++chatListRequest, getChatListRequest: () => chatListRequest,
  getChatListLoad: () => chatListLoad, setChatListLoad: (load) => { chatListLoad = load; },
  getCurrentChatId: () => currentChatId,
  getPermissionModeSavingChatId: () => permissionModeSavingChatId,
  setListedChats: (chats) => { listedChats = chats; },
  chatModels, chatProviders, chatAutoTiers, chatReasoningEfforts, chatUsages,
  chatModes, chatPlans, transientClaudeUsage, providerSupports,
  updateSlashSuggestions,
  setModelControls, modelSelect, renderChatUsage, adoptRunningJob,
  renderChatList: (preserveFolders) => renderChatList(preserveFolders),
  isChatVisible: () => document.visibilityState === "visible" && !chatView.hidden,
  markChatRead: (chatId) => {
    jsonRequest(`/api/chats/${chatId}/read`, "PUT", {})
      .catch((error) => showNotice(error.message));
  },
});

// Clears the open chat's dot and picks up chats read on other devices.
function refreshUnreadChats() {
  if (listedChats.some((chat) => chat.unread)) void loadChatList(true);
}

for (const option of chatListViewOptions) {
  option.addEventListener("click", () => setChatListView(option.dataset.chatListView));
}

let chatActions = null;
const { setChatListView, renderChatList, pickCopyDestination, getSelectedFolderCwd, clearSelectedFolder } = createChatList({
  chatListEl, chatListViewOptions, unreadFilterBtn: document.getElementById("unreadFilterBtn"), localStorage, showNotice, window, document,
  getChatListView: () => chatListView, setChatListViewValue: (view) => { chatListView = view; },
  getListedChats: () => listedChats, getCurrentChatId: () => currentChatId,
  renderChatHeaderTitle, createChatListItem, providerSupports, providerDisplayName,
});

installChatActionsScroll(chatListEl);
createChatSearch({
  document, window, searchView, chatView, searchBtn, messagesEl, jsonRequest, openChat,
  showNotice, showSearchView, closeView: closeSettings, formatChatTimestamp, providerDisplayName,
});
createScheduledTasks({
  document, window, Option, view: scheduleView, button: scheduleBtn, jsonRequest, openChat,
  showView: showScheduleView, closeView: closeSettings,
  confirm: (options) => bureauDialog.confirm(options),
  getProviders: () => [...providerDefinitions.values()]
    .filter((provider) => providerAvailability?.[provider.id]),
  getKnownDirectories: () => [...new Set(listedChats
    .map((chat) => chat.worktree?.source || chat.cwd).filter(Boolean))],
  getDefaults: () => ({
    provider: activeChatProvider(),
    directory: listedChats.find((chat) => chat.id === currentChatId)?.cwd,
  }),
});


setChatListView(chatListView, false);

bindHeaderPopover(chatHeaderActionsBtn, chatHeaderActionsPanel, window);
bindHeaderPopover(visibilityBtn, visibilityPanel, window);
const { startOnFirstVisit } = initializeGuidedTour({
  window, document, sidebar,
  hasProvider: () => Boolean(providerAvailability?.[providerSelect.value]),
  hasChats: () => listedChats.length > 0,
  messages: messagesEl, currentChatJob, abortBtn, steerBtn, sendBtn, showNotice,
  beginPreview() {
    const app = sidebar.closest(".app");
    const restoreSettings = settingsIndex.capture();
    return {
      show(section) {
        app.dataset.tourView = section;
        if (section === "providers") settingsIndex.openPage("agents");
      },
      restore() {
        delete app.dataset.tourView;
        restoreSettings();
      },
    };
  },
  fallbackFocus() {
    if (!settingsView.hidden) return document.getElementById("settingsTitle");
    return input.disabled ? (mobileLayout.matches ? menuBtn : settingsBtn) : input;
  },
});

function renderChatHeaderTitle() {
  renderChatHeaderTitleModule({
    heading: chatHeaderTitle, actionsBtn: chatHeaderActionsBtn,
    actionsPanel: chatHeaderActionsPanel, currentChatId, listedChats, document,
    basePageTitle, i18n: window.bureauI18n, populateChatActionsMenu,
    sectionTitle: !searchView.hidden ? window.bureauI18n.t("chat.search.label")
      : !scheduleView.hidden ? window.bureauI18n.t("schedule.title")
      : chatView.hidden ? window.bureauI18n.t("common.settings") : "",
  });
}

function getChatActions() {
  if (!chatActions) {
    chatActions = createChatActions({
      document, window, getCurrentChatId: () => currentChatId, formatChatTimestamp,
      formatChatUsage, providerDisplayName, providerDefinition, providerSupports, openChat, renameChat,
      setChatPinned, deleteChat, copyChat, sendChatToBureau, showNotice,
    });
  }
  return chatActions;
}

function createChatListItem(c, folderName) {
  return getChatActions().createChatListItem(c, folderName);
}

function populateChatActionsMenu(panel, c) {
  return getChatActions().populateChatActionsMenu(panel, c);
}

const { copyChat, sendChatToBureau } = createChatTransferActions({
  window, getCurrentChatId: () => currentChatId, openChat, openDirectoryPicker,
  pickCopyDestination, jsonRequest, loadChatList, showNotice,
});

async function setChatPinned(chatId, pinned) {
  await jsonRequest(`/api/chats/${chatId}/pin`, "PUT", { pinned });
  await loadChatList(true);
}

async function renameChat(chatId, currentTitle) {
  const title = await bureauDialog.prompt({
    message: window.bureauI18n.t("dialog.chat.rename"),
    value: currentTitle,
    confirmLabel: window.bureauI18n.t("chat.action.rename"),
  });
  if (title === null) return;

  const res = await fetch(`/api/chats/${chatId}/title`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
    body: JSON.stringify({ title }),
  });
  const data = await readApiResponse(res);
  if (!res.ok) {
    showNotice(data.error || window.bureauI18n.t("dialog.chat.renameError"));
    return;
  }
  loadChatList();
}

async function deleteChat(chatId) {
  if (!await bureauDialog.confirm({
    message: window.bureauI18n.t(listedChats.find((chat) => chat.id === chatId)?.worktree
      ? "dialog.chat.deleteWorktree" : "dialog.chat.delete"),
    confirmLabel: window.bureauI18n.t("chat.action.delete"),
  })) return;
  const res = await fetch(`/api/chats/${chatId}`, {
    method: "DELETE", headers: { "X-Bureau-Request": "1" },
  });
  if (!res.ok) {
    const data = await readApiResponse(res);
    showNotice(data.error || window.bureauI18n.t("chat.delete.failed"));
    return;
  }
  const { worktree_kept: keptWorktree } = await readApiResponse(res);
  if (keptWorktree) showNotice(window.bureauI18n.t("chat.worktree.kept", { path: keptWorktree }));
  if (currentChatId === chatId) {
    clearTransientClaudeUsage(chatId);
    currentChatId = null;
    clearBranchNotice();
    currentChatProvider = null;
    renderChatHeaderTitle();
    pendingChatProvider = providerToggles.find(
      (toggle) => providerAvailability?.[toggle.dataset.providerEnabled],
    )?.dataset.providerEnabled || "copilot";
    setModelControls(savedProviderModel(pendingChatProvider), false);
    setProviderControls(pendingChatProvider);
    setModeSelection(pendingChatProvider);
    lastPermissionMode = defaultProviderMode(pendingChatProvider);
    sessionStorage.removeItem("copilot-current-chat");
    pendingPlan = false;
    renderMcpServers();
    messagesEl.innerHTML = "";
    renderChatUsage();
  }
  chatUsages.delete(chatId);
  chatPlans.delete(chatId);
  chatModes.delete(chatId);
  chatModels.delete(chatId);
  chatAutoTiers.delete(chatId);
  chatReasoningEfforts.delete(chatId);
  chatProviders.delete(chatId);
  loadChatList();
}

async function openChat(chatId, refresh = false) {
  const request = ++chatOpenRequest;
  const res = await fetch(`/api/chats/${chatId}`);
  if (res.status === 401) { window.location.href = "/login.html"; return; }
  if (!res.ok) return false;
  const msgs = await res.json();
  if (request !== chatOpenRequest) return false;
  const provider = res.headers.get("X-Bureau-Provider") || chatProviders.get(chatId);
  const mode = permissionModeSavingChatId === chatId ? chatModes.get(chatId)
    : res.headers.get("X-Bureau-Mode") || chatModes.get(chatId);
  const definition = providerDefinition(provider);
  if (!provider || !definition || (providerSupports(provider, "permissions")
      && !definition.modes.includes(mode))) {
    showNotice(window.bureauI18n.t("chat.history.unavailable"));
    return false;
  }
  chatProviders.set(chatId, provider);
  if (currentChatId && currentChatId !== chatId) {
    clearTransientClaudeUsage(currentChatId);
  }
  if (!refresh) clearSelectedFolder();
  pendingChatId = null;
  currentChatId = chatId;
  clearBranchNotice();
  renderChatHeaderTitle();
  if (sessionStorage.getItem("copilot-notification-chat") === chatId) {
    sessionStorage.removeItem("copilot-notification-chat");
  }
  currentChatProvider = provider;
  sessionStorage.setItem("copilot-current-chat", chatId);
  setProviderControls(currentChatProvider);
  void loadUsageStatus(chatId);
  void loadClaudeTurnSettings(chatId);
  if (providerSupports(provider, "permissions")) {
    syncPermissions(mode);
    chatModes.set(chatId, mode);
  } else {
    setModeSelection(provider);
  }
  if (!providerSupports(currentChatProvider, "model_catalog")) {
    chatBranches.delete(chatId);
    if (typeof loadInspectorGitStatus === "function" && !inspectorPanel.hidden) void loadInspectorGitStatus();
  } else {
    setModelControls(chatModels.get(chatId) || savedProviderModel(currentChatProvider), true);
    loadChatBranch(chatId);
  }
  showSettings(false, false);
  pendingPlan = chatPlans.get(chatId) || false;
  renderMcpServers();
  updateChatBusyState();
  renderChatUsage();
  storeVisibleJobState();
  let rewindPointIds = new Set();
  try {
    rewindPointIds = await loadChatRewindPoints(chatId);
  } catch (error) {
    if (currentChatId === chatId) {
      showNotice(window.bureauI18n.t(
        "rewind.error.verify", { error: error.message },
      ));
    }
  }
  if (request !== chatOpenRequest) return false;
  renderChatMessages(msgs, pendingPlan, rewindPointIds);
  staleChats.delete(chatId);
  renderPendingRelease();
  renderActiveJobProgress(chatId);
  await loadChatQueue(chatId);
  if (request !== chatOpenRequest) return false;
  sidebar.classList.add("hidden");
  loadChatList();
  return true;
}

const { renderChatMessages, renderPendingSteerMessages } = createChatHistoryRenderer({
  messagesEl, window, getCurrentChatId: () => currentChatId, chatHistoricalTools,
  toolActivityName, createJobActivityElement, showActivity, displayUserMessage,
  transientClaudeUsage, addMessage, attachPlanActions, activeJobs, renderChatQueue, renderInspector,
});

function loadChatRewindPoints(chatId) {
  const provider = chatProviders.get(chatId);
  if (provider && !providerSupports(provider, "rewind")) return new Set();
  return fetchChatRewindPoints(chatId, { fetch, window, readApiResponse });
}

async function refreshChatMessages(chatId) {
  const response = await fetch(`/api/chats/${chatId}`);
  if (response.status === 401) {
    window.location.href = "/login.html";
    throw new Error(window.bureauI18n.t("app.auth.unauthenticated"));
  }
  const data = await readApiResponse(response);
  if (!response.ok) {
    throw new Error(data.error || window.bureauI18n.t("chat.history.unavailable"));
  }
  if (!Array.isArray(data)) {
    throw new Error(window.bureauI18n.t("chat.history.invalidResponse"));
  }
  if (currentChatId !== chatId) return false;
  let rewindPointIds = new Set();
  try {
    rewindPointIds = await loadChatRewindPoints(chatId);
  } catch (error) {
    showNotice(window.bureauI18n.t(
      "rewind.error.verify", { error: error.message },
    ));
  }
  if (currentChatId !== chatId) return false;
  renderChatMessages(data, chatPlans.get(chatId) || false, rewindPointIds);
  renderPendingRelease();
  renderActiveJobProgress(chatId);
  renderChatQueue(chatId);
  return true;
}

const { showChatRewindDialog, recoverPendingRewind } = createRewindDialog({
  window, document, sessionStorage, fetch, readApiResponse, jsonRequest, showNotice,
  getCurrentChatId: () => currentChatId, getAttachedFiles: () => attachedFiles,
  setAttachedFiles: (files) => { attachedFiles = files; }, input, rewindDialog, rewindFilesMode,
  rewindPrompt, rewindWarning, rewindFilePreview, rewindStatus, rewindApply, rewindVerify,
  rewindCancel, loadChatList, openChat, refreshChatMessages, renderAttachmentPreviews, attachmentPicker,
  attachmentBtn, autoResize, newRequestId,
});

function attachPlanActions(element) {
  if (element.querySelector(".plan-actions")) return;
  const actions = document.createElement("div");
  actions.className = "plan-actions interaction-choices inline-choices";
  for (const [label, path] of [
    [window.bureauI18n.t("chat.plan.approve"), "/api/chat/plan/approve"],
    [window.bureauI18n.t("chat.plan.cancel"), "/api/chat/plan/cancel"],
  ]) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    if (path.endsWith("approve")) {
      button.dataset.planApprove = "true";
      button.className = "primary";
    }
    button.addEventListener("click", async () => {
      if (busy || isCurrentChatBusy()) return;
      if (path.endsWith("approve")) {
        await approvePlanAsync();
        return;
      }
      busy = true;
      actions.querySelectorAll("button").forEach((item) => { item.disabled = true; });
      const placeholder = path.endsWith("approve")
        ? addMessage(window.bureauI18n.t("job.plan.running"), "bot pending")
        : null;
      try {
        const actionChatId = currentChatId;
        const data = await jsonRequest(path, "POST", {});
        placeholder?.remove();
        actions.remove();
        if (actionChatId) chatPlans.set(actionChatId, false);
        if (data.usage && actionChatId) chatUsages.set(actionChatId, data.usage);
        if (currentChatId === actionChatId) {
          pendingPlan = false;
          if (data.reply) addMessage(data.reply, "bot", data.model, data.ts, data.message_usage);
          renderChatUsage();
        }
        loadChatList();
        showNotice(path.endsWith("cancel")
          ? window.bureauI18n.t("job.plan.cancelled") : "");
      } catch (err) {
        placeholder?.remove();
        actions.querySelectorAll("button").forEach((item) => { item.disabled = false; });
        showNotice(err.message);
      } finally {
        busy = false;
        updateChatBusyState();
      }
    });
    actions.append(button);
  }
  element.insertBefore(actions, element.querySelector(".msg-metadata"));
  updateChatBusyState();
}

const { findJobThoughtElements, findJobProgressElement, rememberJobProgressElement,
  renderJobControls, renderJobProgress, renderActiveJobProgress, storeVisibleJobState,
  removeJobProgress } = createJobProgressRenderer({
  window, document, messagesEl, interactionChoicesEl, activeJobs, chatContexts,
  abortBtn, abortBtnLabel, abortSubmissions, getCurrentChatId: () => currentChatId,
  getPendingChatId: () => pendingChatId, getModelCatalogMetadata: () => modelCatalogMetadata,
  providerSupports, renderJobImagesModule, addMessage, renderMarkdown, rememberJob,
  restoreThinkingState, createJobActivityElement, showActivityName, renderChatUsage,
  renderJobInteractions: (job) => renderJobInteractions(job), renderInspector, jsonRequest,
  reconcileJob: (job) => reconcileJob(job),
  showNotice, updateChatBusyState: () => updateChatBusyState(),
});

const { renderJobInteractions, renderInteractionChoices, submitInteractionDecision } = createJobInteractions({
  window, document, messagesEl, interactionChoicesEl, interactionSubmissions, input,
  currentChatJob, findJobProgressElement, findJobThoughtElements, addMessage, autoResize,
  setBusy: (value) => { busy = value; }, updateChatBusyState: () => updateChatBusyState(),
  fetch, readApiResponse,
});

async function loadChatQueue(chatId) {
  const res = await fetch(`/api/chats/${chatId}/queue`, { cache: "no-store" });
  if (res.status === 401) {
    window.location.href = "/login.html";
    return;
  }
  const data = await readApiResponse(res);
  if (!res.ok) {
    throw new Error(data.error || window.bureauI18n.t("job.queue.unavailable"));
  }
  chatQueues.set(chatId, data.items || []);
  renderChatQueue(chatId);
}

function currentChatJob() {
  return getCurrentChatJob(activeJobs, currentChatId || pendingChatId);
}

async function streamChat(formData, pending, activity, job) {
  formData.append("async", "true");
  formData.append("request_id", job.id);
  rememberJobProgressElement(job, pending, activity);
  await startJobRequest("/api/chat/stream", { method: "POST", body: formData }, job);
  return waitForJob(job);
}

function newRequestId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function isCurrentChatBusy() {
  return isChatBusy(activeJobs, currentChatId || pendingChatId);
}

let worktreeStarting = false;
async function startWorktreeChat() {
  // Creating a checkout takes time: a second request would leave an extra one.
  if (worktreeStarting) return false;
  worktreeStarting = true;
  try {
    return await createNewChat(activeChatProvider(), permissionModeSelects[0].value, null, true);
  } finally {
    worktreeStarting = false;
  }
}

const { renderPromptSuggestion, setPromptSuggestion, beginSuggestionSync } = createPromptSuggestion({
  document, sessionStorage, input, container: document.getElementById("promptSuggestion"),
  dismissButton: document.getElementById("promptSuggestionDismiss"), autoResize,
  getCurrentChatId: () => currentChatId,
  isAvailable: () => !isCurrentChatBusy() && !busy && !pendingPlan,
});

const { updateChatBusyState: renderChatBusyState } = createChatBusyState({
  window, document, currentChatJob, isCurrentChatBusy, getCurrentChatId: () => currentChatId,
  getPendingChatProvider: () => pendingChatProvider, getProviderAvailability: () => providerAvailability,
  getPermissionModeSaving: () => permissionModeSaving, getPendingPlan: () => pendingPlan,
  getBusy: () => busy, chatProviders, input, sendBtn, sendBtnLabel, steerBtn, attachmentBtn, badgeStartBtn, providerSupports,
  isInBureauDirectory: () => pendingChatId ? !!chatsInBureauDirectory.get(pendingChatId)
    : document.body.dataset.inBureau === "true",
  renderJobControls, renderInteractionChoices, renderInspector,
});

function updateChatBusyState() {
  renderChatBusyState();
  renderPromptSuggestion();
}

async function jobFetch(job, url, options = {}) {
  const controller = new AbortController();
  jobControllers.set(job.id, controller);
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const res = await fetch(url, {
      ...options,
      headers: { ...options.headers, "X-Bureau-Request": "1" },
      signal: controller.signal,
    });
    const data = await readApiResponse(res);
    return { res, data };
  } finally {
    clearTimeout(timeout);
    if (jobControllers.get(job.id) === controller) jobControllers.delete(job.id);
  }
}

function handleJobSnapshot(snapshot, event) {
  if (!acceptJobEvent(event, { allowCurrent: true })
    || !Array.isArray(snapshot?.jobs)) return;
  for (const data of snapshot.jobs) applyIncomingJobState(data, true);
  refreshReceivedChats(snapshot.chat_revision);
}

function handleChatsEvent(data, event) {
  if (acceptJobEvent(event)) refreshReceivedChats(data.revision);
}

function refreshReceivedChats(revision) {
  syncChatRevision(revision).catch((error) => {
    showNotice(`${window.bureauI18n.t("chat.transfer.listUnavailable")}: ${error.message}`);
  });
}

function handleJobEvent(data, event) {
  if (acceptJobEvent(event)) applyIncomingJobState(data, true);
}

function handleJobResync() {
  void loadChatList().then((loaded) => {
    if (loaded) return recoverKnownJobs();
    return undefined;
  }).catch((error) => {
    console.error(
      "Impossibile riallineare i job dopo la risincronizzazione",
      error,
    );
    showNotice(window.bureauI18n.t("job.request.connectionSuspended"));
  });
}

function handleSuggestionEvent(data, event) {
  if (acceptJobEvent(event)) setPromptSuggestion(data.chat_id, data.text);
}

const jobConnectionStatus = createJobConnectionStatus({
  window, navigator, fetch, showNotice, getNotice: () => chatNotice.textContent,
  hasPendingJobs: () => activeJobs.size > 0, isServiceRestarting,
});

function clearJob(job) {
  clearJobState(job);
  if (!activeJobs.size) jobConnectionStatus.clearNotice();
}

function initializeJobEventStream() {
  if (jobEventStream) return;
  jobEventStream = openJobEventStream({
    onSnapshot: handleJobSnapshot,
    onJob: handleJobEvent,
    onChats: handleChatsEvent,
    onSuggestion: handleSuggestionEvent,
    onResync: handleJobResync,
    onOpen: jobConnectionStatus.onOpen,
    onError: jobConnectionStatus.onError,
    onRecover: recoverKnownJobs,
  });
}

window.addEventListener("online", () => jobEventStream?.recover());
window.addEventListener("pageshow", (event) => {
  if (event.persisted) jobEventStream?.recover();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") return;
  jobEventStream?.recover();
  refreshUnreadChats();
});

const { startJobRequest, applyIncomingJobState, reconcileJob, recoverKnownJobs, waitForJob } = createJobController({
  window, jobFetch, showNotice, clearJob, rememberJob, activeJobs, restorePendingJob,
  getCurrentChatId: () => currentChatId, getPendingChatId: () => pendingChatId,
  setPendingChatId: (chatId) => { pendingChatId = chatId; },
  jobEventWaiters, terminalJobResults, jobReconciliations, jobEventVersions,
  completedJobIds, completedJobOrder, toolActivityName, chatQueues, findJobProgressElement,
  setThinkingMessage, renderJobProgress, renderChatQueue, loadChatList, loadChatQueue, loadChatBranch,
  loadUsageStatus, setPromptSuggestion, canClearNotice: () => !jobEventStream || jobEventStream.isConnected(),
});

const { submitGuidance } = createJobGuidance({
  state: {
    get providerAvailability() { return providerAvailability; },
    get pendingChatProvider() { return pendingChatProvider; },
    get busy() { return busy; }, set busy(value) { busy = value; },
    get permissionModeSaving() { return permissionModeSaving; },
    get pendingPlan() { return pendingPlan; },
    get attachedFiles() { return attachedFiles; },
    get currentChatId() { return currentChatId; },
    get pendingChatId() { return pendingChatId; },
  },
  input, window, chatProviders, newRequestId, updateChatBusyState,
  jsonRequest, loadChatQueue, showNotice, rememberJob, renderPendingSteerMessages, autoResize,
});

steerBtn.addEventListener("click", () => {
  const job = currentChatJob();
  if (job) submitGuidance(job, "steer");
});

async function approvePlanAsync() {
  const chatId = currentChatId;
  const job = {
    id: newRequestId(), chat_id: chatId, accepted: false,
    autoModel: modelForSelection(modelSelect.value) === "auto",
  };
  rememberJob(job);
  const pending = addMessage("Copilot sta eseguendo il piano...", "bot pending");
  const activity = document.createElement("div");
  messagesEl.append(activity);
  rememberJobProgressElement(job, pending, activity);
  try {
    await startJobRequest("/api/chat/plan/approve", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ async: true, request_id: job.id, chat_id: chatId }),
    }, job);
    const data = await waitForJob(job);
    chatPlans.set(chatId, false);
    if (currentChatId === chatId) pendingPlan = false;
    await loadChatList();
    if (currentChatId === chatId && settingsView.hidden && sidebarViews.hidden) {
      await openChat(chatId, true);
    } else {
      staleChats.add(chatId);
    }
  } catch (err) {
    showNotice(err.message);
  } finally {
    removeJobProgress(job);
    updateChatBusyState();
  }
}

const { sendCommand, hasPendingRelease, canRevisePendingRelease, revisePendingRelease, renderPendingRelease } = createChatCommand({
  state: {
    get currentChatId() { return currentChatId; },
    get pendingChatId() { return pendingChatId; },
    get busy() { return busy; },
  },
  window, document, localStorage, AUTO_TIER_STORAGE_KEY, REASONING_EFFORT_STORAGE_KEY,
  jsonRequest, addMessage, loadChatList, isCopilotProvider,
  chatProviders, chatAutoTiers, chatReasoningEfforts, setModelControls,
  modelStorageKey, chatModels, loadChatBranch, chatCwdNames, directoryName, setInBureauDirectory,
  renderChatUsage, loadInspectorGitStatus, inspectorPanel, chatUsages, showNotice, currentChatJob,
});

const { submitChat } = createChatSubmit({
  state: {
    get currentChatId() { return currentChatId; }, set currentChatId(value) { currentChatId = value; },
    get pendingChatId() { return pendingChatId; }, set pendingChatId(value) { pendingChatId = value; },
    get currentChatProvider() { return currentChatProvider; }, set currentChatProvider(value) { currentChatProvider = value; },
    get pendingChatProvider() { return pendingChatProvider; }, set pendingChatProvider(value) { pendingChatProvider = value; },
    get providerAvailability() { return providerAvailability; }, set providerAvailability(value) { providerAvailability = value; },
    get busy() { return busy; }, set busy(value) { busy = value; },
    get permissionModeSaving() { return permissionModeSaving; }, set permissionModeSaving(value) { permissionModeSaving = value; },
    get pendingPlan() { return pendingPlan; }, set pendingPlan(value) { pendingPlan = value; },
    get attachedFiles() { return attachedFiles; }, set attachedFiles(value) { attachedFiles = value; },
    get lastPermissionMode() { return lastPermissionMode; }, set lastPermissionMode(value) { lastPermissionMode = value; },
  },
  window, document, sessionStorage, input, modelSelect, reasoningSelect, permissionModeSelects,
  attachmentPicker, attachmentBtn, messagesEl, chatProviders,
  chatModels, chatAutoTiers, chatReasoningEfforts, chatUsages, chatPlans, showNotice,
  currentChatJob, submitInteractionDecision, submitGuidance, isCurrentChatBusy, ensureCwdChat,
  isDirectoryPickerCommand, openDirectoryPicker, modelForSelection, autoTiersAvailable,
  tierForSelection, reasoningControlsAvailable, selectedPermissions, canUseMcpMentions,
  extractMcpMentions, providerSupports, selectedMcpServerIds, renderMcpServers,
  updateChatBusyState, addMessage, autoResize, renderAttachmentPreviews, createJobActivityElement,
  sendCommand, hasPendingRelease, canRevisePendingRelease, revisePendingRelease, newRequestId, rememberJob, streamChat, refreshChatMessages, loadChatList,
  rememberTransientClaudeUsage, setProviderControls, setModelControls, renderChatUsage,
  attachPlanActions, openChat, updateSlashSuggestions, isNativeSkill, startWorktreeChat, runRootCommand,
});
form.addEventListener("submit", submitChat);
badgeStartBtn.addEventListener("click", () => {
  // submitChat reads the input synchronously, so an unsent draft can be restored.
  const draft = input.value;
  input.value = "/badge";
  form.requestSubmit();
  input.value = draft;
  autoResize();
});

input.addEventListener("keydown", (e) => {
  const isTouchOrMobile = mobileLayout.matches || window.matchMedia("(pointer: coarse)").matches;
  if (e.key === "Enter" && !e.shiftKey && !isTouchOrMobile) {
    e.preventDefault();
    form.requestSubmit();
  }
});

newChatBtn.addEventListener("click", async () => {
  if (!providerAvailability?.[providerSelect.value]) return;
  chatOpenRequest += 1;
  const mode = defaultProviderMode(providerSelect.value);
  const cwd = providerSupports(providerSelect.value, "working_directory")
    ? getSelectedFolderCwd() : null;
  await createNewChat(providerSelect.value, mode, cwd);
});

logoutBtn.addEventListener("click", async () => {
  jobEventStream?.close();
  jobEventStream = null;
  await fetch("/api/logout", {
    method: "POST", headers: { "X-Bureau-Request": "1" },
  });
  window.location.href = "/login.html";
});

menuBtn.addEventListener("click", () => {
  sidebar.classList.toggle("hidden");
});

async function restoreChat() {
  try {
    const storedJobs = sessionStorage.getItem("copilot-pending-jobs");
    const storedLegacyJob = sessionStorage.getItem("copilot-pending-job");
    const restoredJobs = storedJobs
      ? JSON.parse(storedJobs)
      : storedLegacyJob ? [JSON.parse(storedLegacyJob)] : [];
    if (!Array.isArray(restoredJobs)) {
      throw new Error(window.bureauI18n.t("job.request.invalidList"));
    }
    for (const job of restoredJobs) activeJobs.set(job.id, job);
    persistActiveJobs();
    sessionStorage.removeItem("copilot-pending-job");
    await loadChatList();
    const chatId = sessionStorage.getItem("copilot-notification-chat")
      || sessionStorage.getItem("copilot-current-chat")
      || restoredJobs.find((job) => job.chat_id)?.chat_id;
    if (chatId) await openChat(chatId, true);
    else {
      updateChatBusyState();
      if (document.activeElement === document.body) input.focus();
    }
    await recoverPendingRewind();
    await Promise.all(restoredJobs.map((job) => restorePendingJob(job)));
  } catch (err) {
    showNotice(window.bureauI18n.t("chat.restore.failed", {
      error: err.message,
    }));
  }
}

async function initializeProviderUi() {
  try {
    await loadProviderCatalog();
    await loadProviderSettings();
    initializeJobEventStream();
    await restoreChat();
    const provider = activeChatProvider();
    setProviderControls(provider);
    setModeSelection(provider, lastPermissionMode);
    syncChatFeatures();
  } catch (error) {
    providersSettingsStatus.textContent = window.bureauI18n.t("settings.providers.loadError", { error: error.message });
    showNotice(providersSettingsStatus.textContent);
  }
}

void initializeProviderUi().then(startOnFirstVisit);
loadThemeSettings();
void loadRootAccess();

const { loadServiceUpdate } = createServiceUpdates({
  document, window, fetch, readApiResponse, showNotice, settingsBtn,
  showUpdates: () => {
    showSettings(true);
    settingsIndex.openPage(
      "service", document.getElementById("updateSettingsTitle").closest(".settings-block"),
    );
  },
  onSummary: settingsSummary("service"),
  isBusy: () => busy || activeJobs.size > 0,
});

loadServiceUpdate();
setInterval(() => {
  if (!document.hidden) loadServiceUpdate();
}, 10 * 60 * 1000);
initializeLanguageSettings(document, window.bureauI18n);
