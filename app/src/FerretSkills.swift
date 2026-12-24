import Foundation

struct FerretSkill: CaseIterable, Equatable {
    let id: String
    let title: String
    let detail: String
    let icon: String

    var collaboration: Bool { ["herdr-helper", "ferret-helpers"].contains(id) }
    var preview: Bool { id == "ferret-preview" }
    var mirrorOnly: Bool { id == "ferret-remote" }
    static var globalSkills: [FerretSkill] { allCases.filter { !$0.mirrorOnly && !$0.preview } }

    static let allCases = [
        FerretSkill(id: "ferret-manage", title: "本机管理", detail: "查询额度、切换 Codex 账号和新建镜像", icon: "slider.horizontal.3"),
        FerretSkill(id: "ferret-remote", title: "远程工作区", detail: "读写远端文件、运行任务和同步缓存", icon: "externaldrive.connected.to.line.below"),
        FerretSkill(id: "ferret-preview", title: "文件预览", detail: "随「Agent 集成」中的文件预览总开关启停", icon: "eye"),
        FerretSkill(id: "ferret-helpers", title: "Codex 子代理", detail: "仅 Codex 使用，由「Agent 协作 → 桌面端」自动配置", icon: "person.2"),
        FerretSkill(id: "herdr-helper", title: "Herdr 协作", detail: "由「Agent 协作 → Herdr」自动配置技能，需安装 hc", icon: "terminal")
    ]
}

struct FerretSkills {
    enum State: String {
        case missing = "未安装", current = "已安装", different = "内容不同", protected = "路径冲突", unavailable = "资源缺失"
    }
    let source: URL
    let root: URL
    let codexSkills: URL
    let backups: URL
    private let fm = FileManager.default

    init(home: URL = FileManager.default.homeDirectoryForCurrentUser, source: URL? = nil) {
        let bundled = Bundle.main.resourceURL?.appendingPathComponent("skills")
        self.source = source ?? bundled.flatMap { FileManager.default.fileExists(atPath: $0.path) ? $0 : nil }
            ?? URL(fileURLWithPath: ROOT).appendingPathComponent("docs/skills")
        root = home.appendingPathComponent(".agents/skills")
        let custom = ProcessInfo.processInfo.environment["CODEX_HOME"]
        let codex = home == FileManager.default.homeDirectoryForCurrentUser && custom?.isEmpty == false
            ? URL(fileURLWithPath: (custom! as NSString).expandingTildeInPath) : home.appendingPathComponent(".codex")
        codexSkills = codex.appendingPathComponent("skills")
        backups = home.appendingPathComponent("Library/Application Support/Ferret/SkillBackups")
    }

    private func type(_ url: URL) throws -> FileAttributeType? {
        do { return try fm.attributesOfItem(atPath: url.path)[.type] as? FileAttributeType }
        catch CocoaError.fileReadNoSuchFile { return nil }
    }

    func directory(for skill: FerretSkill) -> URL {
        skill.id == "ferret-helpers" ? codexSkills : root
    }

    func state(_ skill: FerretSkill) -> State {
        let origin = source.appendingPathComponent(skill.id)
        let root = directory(for: skill)
        let target = root.appendingPathComponent(skill.id)
        guard fm.fileExists(atPath: origin.appendingPathComponent("SKILL.md").path) else { return .unavailable }
        do {
            guard let kind = try type(target) else { return .missing }
            let entry = try type(target.appendingPathComponent("SKILL.md"))
            if skill.collaboration && kind == .typeDirectory && entry == nil { return .missing }
            guard kind == .typeDirectory, entry == .typeRegular
            else { return .protected }
            // Ignore extra local files, including Python caches. Never follow nested links.
            return try matches(origin, target) ? .current : .different
        } catch { return .protected }
    }

    private func matches(_ origin: URL, _ target: URL) throws -> Bool {
        for file in try fm.contentsOfDirectory(at: origin, includingPropertiesForKeys: nil) {
            let dest = target.appendingPathComponent(file.lastPathComponent)
            let kind = try type(file)
            let existing = try type(dest)
            if existing == .typeSymbolicLink { throw CocoaError(.fileReadNoPermission) }
            guard kind == existing else { return false }
            if kind == .typeDirectory {
                if try !matches(file, dest) { return false }
            } else if kind != .typeRegular || !fm.contentsEqual(atPath: file.path, andPath: dest.path) {
                return false
            }
        }
        return true
    }

    @discardableResult
    func apply(_ skill: FerretSkill, expected: State, remove: Bool = false) throws -> URL? {
        guard !skill.preview, FerretSkill.allCases.contains(skill), remove || !skill.mirrorOnly, state(skill) == expected,
              remove ? [.current, .different].contains(expected) : [.missing, .different].contains(expected)
        else { throw CocoaError(.fileWriteFileExists) }
        let root = directory(for: skill)
        let target = root.appendingPathComponent(skill.id)
        let backup = backups.appendingPathComponent(skill.id + "-" + UUID().uuidString)
        try fm.createDirectory(at: root, withIntermediateDirectories: true)
        if expected != .missing {
            try fm.createDirectory(at: backups, withIntermediateDirectories: true,
                                   attributes: [.posixPermissions: 0o700])
        }
        if remove {
            try fm.moveItem(at: target, to: backup)
            return backup
        }
        let stage = root.appendingPathComponent(".ferret-" + UUID().uuidString)
        defer { try? fm.removeItem(at: stage) }
        try fm.copyItem(at: source.appendingPathComponent(skill.id), to: stage)
        if expected == .different { try fm.moveItem(at: target, to: backup) }
        do { try fm.moveItem(at: stage, to: target) }
        catch {
            if expected == .different { try fm.moveItem(at: backup, to: target) }
            throw error
        }
        return expected == .different ? backup : nil
    }
}
