(function initializeFinGraphI18n(root) {
  'use strict';

  const catalogs = {
    'zh-CN': {
      'app.language': '语言',
      'session.history': '会话历史',
      'audit.records': '审计记录',
      'evidence.details': '引用详情',
      'session.search': '搜索问题或文档',
      'session.search.placeholder': '输入关键词',
      'chat.start': '开始研究',
      'chat.send': '发送',
      'document.attach': '添加文档',
      'document.sample': '先用示例财报体验一次',
      'connection.retry': '重试',
    },
    'en-US': {
      'app.language': 'Language',
      'session.history': 'Session history',
      'audit.records': 'Audit log',
      'evidence.details': 'Citation details',
      'session.search': 'Search questions or documents',
      'session.search.placeholder': 'Enter a keyword',
      'chat.start': 'Start research',
      'chat.send': 'Send',
      'document.attach': 'Add document',
      'document.sample': 'Try a sample report',
      'connection.retry': 'Retry',
    },
  };

  const defaultLocale = 'zh-CN';
  const requested = root.FINGRAPH_LOCALE || document.documentElement.lang || defaultLocale;
  let locale = Object.prototype.hasOwnProperty.call(catalogs, requested) ? requested : 'zh-CN';

  function t(key, variables = {}) {
    const catalog = catalogs[locale] || catalogs['zh-CN'];
    let value = catalog[key] ?? catalogs['zh-CN'][key] ?? key;
    Object.entries(variables).forEach(([name, replacement]) => {
      value = value.replaceAll(`{{${name}}}`, String(replacement));
    });
    return value;
  }

  function applyDataI18n(rootNode = document) {
    rootNode.querySelectorAll('[data-i18n]').forEach((node) => {
      const key = node.dataset.i18n;
      const attribute = node.dataset.i18nAttr;
      if (attribute) node.setAttribute(attribute, t(key));
      else node.textContent = t(key);
    });
  }

  function setLocale(nextLocale) {
    if (!Object.prototype.hasOwnProperty.call(catalogs, nextLocale)) return locale;
    locale = nextLocale;
    document.documentElement.lang = locale;
    applyDataI18n();
    document.dispatchEvent(new CustomEvent('fingraph:locale-change', { detail: { locale } }));
    return locale;
  }

  root.FinGraphI18n = { catalogs, defaultLocale, getLocale: () => locale, setLocale, t, applyDataI18n };
  root.t = t;

  document.addEventListener('DOMContentLoaded', () => {
    applyDataI18n();
    const selector = document.getElementById('locale-select');
    if (selector) {
      selector.value = locale;
      selector.addEventListener('change', () => setLocale(selector.value));
    }
  });
})(window);
