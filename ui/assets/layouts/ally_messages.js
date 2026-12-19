// The settings test and the in-game shortcut explain the same sidecar state.
window.cxlAllyMessage = function (reason, language) {
    const messages = {
        ok: ['已显示最近一局队友信息', 'Showing the latest ally summary'],
        not_started: ['还没开局，暂无队友信息', 'No match has started yet'],
        unknown_account: ['未识别出本机账号', 'Could not identify your account'],
        both_local: ['双方都是本机账号，无法区分队友', 'Both players match local accounts'],
        not_coop: ['尚未检测到双人合作对局', 'No two-player co-op match detected'],
        no_history: ['首次组队，没有历史数据', 'First time together, no history'],
        client_unavailable: ['无法连接游戏客户端', 'Game client unavailable'],
        engine_unavailable: ['暂时无法读取队友信息', 'Ally information is temporarily unavailable'],
        disabled: ['已关闭队友摘要，请在叠加层设置中开启', 'Ally summaries are disabled in Overlay settings'],
    };
    return (messages[reason] || messages.engine_unavailable)[language === 'zh' ? 0 : 1];
};
