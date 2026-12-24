import Foundation

extension CodexSwitchCoordinator {
    func removeAccount(id: String) {
        guard !busy, !pendingRecovery, !id.isEmpty, id != "__live__",
              let account = registeredAccounts.first(where: { $0.id == id }) else { return }
        guard id != currentID, !account.isActive else { return finish("请先切换到其他账号。") }
        busy = true
        message = "正在删除本地账号…"
        notifyChange()
        client.removeAccount(id: id) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply) where reply.ok && reply.removedId == id:
                self.busy = false
                self.refreshState()
            case .failure(.cli("active_account", _)):
                self.finish("请先切换到其他账号，再删除此账号。")
            default:
                self.finish("未能确认删除结果，请刷新账号列表。")
            }
        }
    }

    func renameAccount(id: String, label: String) {
        guard !busy else { return }
        guard !pendingRecovery else { return finish("请先修复后台服务。") }
        guard !id.isEmpty, id != "__live__" else { return finish("请选择已登记账号。") }
        let clean = label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return finish("请输入账号名称。") }
        guard registeredAccounts.first(where: { $0.id == id })?.label != clean else { return }
        busy = true
        message = "正在重命名账号…"
        notifyChange()
        client.renameAccount(id: id, label: clean) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let reply) where reply.ok:
                self.busy = false
                self.refreshState()
            case .failure(.cli("invalid_label", _)):
                self.finish("账号名称无效或包含敏感信息，请换一个名称。")
            case .failure(.cli("account_not_found", _)):
                self.finish("重命名失败，账号不存在，请刷新后重试。")
            default:
                self.finish("重命名失败，请刷新后重试。")
            }
        }
    }

    func enrollCurrent(label: String) {
        guard !busy else { return }
        guard !pendingRecovery else { return finish("请先修复后台服务。") }
        let clean = label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return finish("请输入账号名称。") }
        busy = true
        message = "正在登记当前账号…"
        notifyChange()
        client.enrollCurrentAccount(label: clean) { [weak self] result in
            guard let self else { return }
            guard case .success(let reply) = result, reply.ok else {
                return self.finish("登记失败，请核实当前登录状态。")
            }
            self.busy = false
            self.refreshState()
        }
    }
}
