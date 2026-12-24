import Cocoa

func runLiquidGlassTests() throws {
    var checks = 0
    func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        guard condition() else { fatalError("FAIL Liquid Glass: " + message) }
    }

    func hoverEvent(_ type: NSEvent.EventType) -> NSEvent {
        NSEvent.enterExitEvent(with: type, location: .zero, modifierFlags: [], timestamp: 0,
                               windowNumber: 0, context: nil, eventNumber: 0, trackingNumber: 0, userData: nil)!
    }

    _ = NSApplication.shared
    let enter = hoverEvent(.mouseEntered)
    let exit = hoverEvent(.mouseExited)
    for name: NSAppearance.Name in [.aqua, .darkAqua] {
        let appearance = NSAppearance(named: name)!
        let content = try LiquidGlassFixture.popover(appearance: appearance, short: true)
        let root = content.view as! AdaptiveView
        let views = uiDescendants(root)
        let scroll = views.compactMap { $0 as? NSScrollView }.first!
        expect(root.fillColor == .clear, "native popover shell stays visible")
        expect(!scroll.drawsBackground && (scroll.documentView as? AdaptiveView)?.fillColor == .clear,
               "card viewport and document are transparent")
        let cards = views.compactMap { $0 as? QuotaCardView }
        expect(cards.map(\.title) == ["DeepSeek", "Codex", "Antigravity", "MiniMax"], "four cards in order")
        expect(cards.allSatisfy { $0.radius == 14 }, "quota cards use 14 pt continuous corners")
        expect(views.compactMap { $0 as? ConnectionBarView }.first?.radius == 12, "telemetry uses 12 pt corners")
        expect(content.testProxyStatusFits, "long proxy address leaves room for connection status")
        expect(content.testViewportHeight < content.testDocumentHeight, "short popover scrolls")
        let viewport = views.compactMap { $0 as? QuotaScrollViewport }.first!
        let fade = viewport.testFadeLayer!
        expect((fade.colors as! [CGColor]).last?.alpha == 0, "more cards fade at the bottom edge")
        content.testSetScrollOffset(content.testDocumentHeight)
        let scrolledFade = viewport.testFadeLayer!.colors as! [CGColor]
        expect(scrolledFade.first?.alpha == 0 && scrolledFade.last?.alpha == 1,
               "scrolling to the bottom moves the fade to the top edge")
        content.scrollToTop()

        let header = views.compactMap { $0 as? PopoverHeaderView }.first!
        let buttons = uiDescendants(header).compactMap { $0 as? TintButton }
        expect(buttons.count == 3 && buttons.allSatisfy { $0.bounds.size == NSSize(width: 26, height: 26) },
               "header has three 26 pt controls")
        if #available(macOS 26.0, *) {
            let group = uiDescendants(header).compactMap { $0 as? NSGlassEffectContainerView }.first!
            let effects = uiDescendants(group.contentView!).compactMap { $0 as? NSGlassEffectView }
            expect(effects.count == 3, "header controls are batched by AppKit")
            for effect in effects {
                expect(effect.contentView?.subviews.first is TintButton, "button is inside glass contentView")
                expect(effect.cornerRadius == 13 && effect.style == .regular, "native circular control")
                if #available(macOS 27.0, *) {
                    expect(effect.effectIsInteractive, "header controls use interactive glass")
                }
            }
        }

        let target = LiquidGlassFixture.window(appearance: appearance)
        let window = target.window
        let canvas = window.contentView as! NSVisualEffectView
        expect(canvas.blendingMode == .behindWindow && canvas.material == .underWindowBackground,
               "AppKit composites the window backdrop")
        expect(window.titlebarAppearsTransparent && window.titlebarSeparatorStyle == .none
               && window.styleMask.contains(.fullSizeContentView), "title bar shares the window canvas")
        let sidebar = uiDescendants(canvas).compactMap { $0 as? GlassSurface }.first!
        let brand = uiDescendants(sidebar).compactMap { $0 as? NSTextField }.first { $0.stringValue == "Ferret" }!
        let sidebarViews = uiDescendants(sidebar)
        let sidebarButtons = sidebarViews.compactMap { $0 as? TintButton }
        expect(sidebarViews.filter { $0 is GlassSurface }.count == 1
               && sidebarButtons.count == 6 && sidebarButtons.allSatisfy { $0.glassSurface == nil },
               "all six sidebar actions use plain TintButtons inside one glass surface")
        if name == .aqua {
            let rows = sidebarViews.compactMap { $0 as? ServerRowView }
            let selected = NSColor(cgColor: rows[0].layer!.backgroundColor!)!.usingColorSpace(.sRGB)!
            let edge = rows[0].layer!.borderColor!
            let unselected = rows[1].layer!.backgroundColor!
            let backdrop: CGFloat = 0.98
            let gray = selected.redComponent * selected.alphaComponent + backdrop * (1 - selected.alphaComponent)
            expect(backdrop - gray >= 0.09 && unselected.alpha == 0,
                   "light sidebar selection darkens the backdrop by at least 9 percentage points")
            expect(edge.alpha >= 0.06 && rows[0].layer!.borderWidth == 1 && rows[1].layer!.borderWidth == 0,
                   "only the selected row has a visible outline")
        }
        let bento = target.workspaceView!.bento
        let overview = uiDescendants(bento).compactMap { $0 as? GlassPlate }
        expect(target.settingsButton?.title == "设置" && target.mcpSettings?.isHidden == true,
               "MCP settings are a separate sidebar destination")
        for size in LiquidGlassFixture.windowSizes {
            window.setContentSize(size)
            canvas.superview?.layoutSubtreeIfNeeded()
            expect(canvas.bounds.size == size, "window content size")
            expect(sidebar.frame.width == 222 && sidebar.frame.minX == 9, "sidebar floats inside the 240 pt region")
            let gearBox = target.settingsButton!.convert(target.settingsButton!.bounds, to: nil)
            let account = sidebarButtons.first { $0.title == "Codex 账号切换" }!
            let accountBox = account.convert(account.bounds, to: nil)
            expect(account.superview === target.settingsButton?.superview && accountBox.size == gearBox.size
                   && accountBox.minX == gearBox.minX, "Codex and settings share a single sidebar layer")
            let add = sidebarButtons.first { $0.title == "添加服务器" }!
            let bottom = sidebar.convert(sidebar.bounds, to: nil).minY
            expect(abs(gearBox.minY - bottom - 8) < 1 && abs(accountBox.minY - gearBox.maxY - 8) < 1
                   && add.convert(add.bounds, to: nil).minY > accountBox.maxY,
                   "server actions precede Codex and bottom-pinned settings")
            expect(overview.count == 1 && abs(overview[0].frame.width - bento.bounds.width) < 1,
                   "Mirror overview uses the full width")
            let frame = canvas.superview!
            let hero = target.serverActionButtons.map { $0.convert($0.bounds, to: frame) }
            expect(hero.allSatisfy { frame.bounds.contains($0) && $0.height == 26 }, "Hero controls fit")
            let workspace = target.workspaceView!
            let workspaceEdge = workspace.convert(workspace.bounds, to: frame).maxX
            expect(abs(hero.last!.maxX - workspaceEdge) < 0.5 && abs(frame.bounds.maxX - workspaceEdge - 24) < 0.5,
                   "Hero and workspace share the 24 pt trailing inset")
            for (button, box) in zip(target.serverActionButtons, hero) {
                let hit = frame.hitTest(NSPoint(x: box.midX, y: box.midY))
                expect(hit === button || hit?.isDescendant(of: button) == true, "transparent title bar passes clicks to Hero")
            }
            if #available(macOS 26.0, *) {
                let traffic = window.standardWindowButton(.closeButton)!
                let box = traffic.convert(traffic.bounds, to: frame)
                let sidebarBox = sidebar.convert(sidebar.bounds, to: frame)
                let brandBox = brand.convert(brand.bounds, to: frame)
                expect(sidebarBox.insetBy(dx: 8, dy: 8).contains(box) && !box.intersects(brandBox),
                       "traffic lights sit inside the curved sidebar above the brand")
            }
            let host = target.headerHost
            let hostWidth = (host.stringValue as NSString).size(withAttributes: [.font: host.font!]).width
            expect(host.bounds.width + 1 >= hostWidth, "SSH alias fits in the Hero")
            let rows = uiDescendants(canvas).compactMap { $0 as? MainWorkspaceRowView }
            expect(rows.count == 3 && rows.allSatisfy { $0.frame.width > 460 }, "mirror cards fit the workspace")
        }

        let panel = LiquidGlassFixture.agentPanel(appearance: appearance, extraAgent: true)
        let panelSurface = panel.window!.contentView as! NSVisualEffectView
        panelSurface.layoutSubtreeIfNeeded()
        expect(panelSurface.bounds.size == LiquidGlassFixture.agentPanelSize,
               "Agent management fits its standalone panel")
        expect(panelSurface.material == .sheet && panelSurface.blendingMode == .behindWindow,
               "Agent management uses native sheet material")
        let panelViews = uiDescendants(panelSurface)
        let names = Set(panelViews.compactMap { ($0 as? NSTextField)?.stringValue })
        expect(["Antigravity", "Codex", "DSH", "MiniMax Code", "Workbench"].allSatisfy(names.contains) && !names.contains("ZCode"),
               "Agent management renders installed rows and hides uninstalled ones")
        let panelButtons = panelViews.compactMap { $0 as? NSButton }.filter { !$0.isHiddenOrHasHiddenAncestor }
        expect(!panelButtons.isEmpty && panelButtons.allSatisfy {
            let frame = $0.convert($0.bounds, to: panelSurface)
            return frame.width > 0 && frame.minX >= 0 && frame.maxX <= panelSurface.bounds.maxX + 1
        }, "Agent management controls fit the panel width")
        let panelActions = panelButtons.compactMap { $0 as? TintButton }.filter(\.isEnabled)
        expect(Set(panelActions.map(\.title)) == ["刷新", "解绑旧 Magpie", "同步镜像", "返回"],
               "Agent management actions use adaptive foregrounds")
        appearance.performAsCurrentDrawingAppearance {
            let sheet = luminance(name == .aqua ? .white : Theme.hex(0x181819))
            for action in panelActions {
                let titleColor = action.attributedTitle.attribute(.foregroundColor, at: 0, effectiveRange: nil)
                    as! NSColor
                expect(contrast(luminance(titleColor), compositeLuminance(action.fill, over: sheet)) >= 4.5,
                       "Agent management action text contrast")
            }
        }
        let panelGlass = panelViews.compactMap { $0 as? GlassSurface }
        expect(panelGlass.allSatisfy { glass in uiDescendants(glass).compactMap { $0 as? GlassSurface }.count == 1 },
               "Agent management keeps a single glass layer per control")
        let rows = panelViews.compactMap { $0 as? GlassPlate }
        expect(rows.count == 5, "Agent management gives all rows their own plate")
        if name == .aqua {
            appearance.performAsCurrentDrawingAppearance {
                for row in rows {
                    let backing = compositeLuminance(row.fillColor, over: 1)
                    let stroke = compositeLuminance(row.strokeColor, over: backing)
                    expect(1 - backing >= 0.05 && contrast(stroke, backing) >= 1.2 && row.layer?.borderWidth == 1,
                           "Light Agent rows distinguish the sheet, plate and border")
                }
            }
        }
        for (id, expected) in [("antigravity", NSControl.StateValue.on), ("codex", .on), ("minimax", .off)] {
            let row = rows.first { $0.identifier?.rawValue == "agent-\(id)" }!
            let toggle = uiDescendants(row).compactMap { $0 as? NSSwitch }.first!
            expect(toggle.state == expected, "Agent switch reflects its enabled state in both appearances")
        }
        let dshRow = panelViews.first { $0.identifier?.rawValue == "agent-dsh" }!
        let range = uiDescendants(dshRow).compactMap { $0 as? NSPopUpButton }.first!
        let toggle = uiDescendants(dshRow).compactMap { $0 as? NSSwitch }.first!
        expect(!toggle.isEnabled && range.itemArray.compactMap { $0.representedObject as? String } == ["global"],
               "An Agent with only global scope requires an explicit range selection")
        var settings: (String, Bool, AgentScope?)?
        panel.content.onApply = { id, _, enabled, scope in settings = (id, enabled, scope) }
        range.selectItem(withTitle: AgentScope.global.label)
        _ = range.sendAction(range.action, to: range.target)
        expect(toggle.isEnabled && settings == nil, "Choosing global alone does not enable an Agent")
        toggle.state = .on
        _ = toggle.sendAction(toggle.action, to: toggle.target)
        expect(settings?.0 == "dsh" && settings?.1 == true && settings?.2 == .global,
               "Agent toggle submits the selected ID and explicit scope")

        let primary = uiDescendants(canvas).compactMap { $0 as? TintButton }.first { $0.title == "新建远端镜像" }!
        if #available(macOS 26.0, *) {
            let effect = uiDescendants(primary.glassSurface!).compactMap { $0 as? NSGlassEffectView }.first!
            expect(effect.tintColor != nil, "primary button has semantic glass tint")
            if #available(macOS 27.0, *) {
                expect(effect.effectIsInteractive && primary.glassSurface!.handlesNativeHover,
                       "enabled interactive glass handles native hover")
                primary.mouseEntered(with: enter)
                expect(primary.layer?.backgroundColor?.alpha == 0, "native hover avoids a second backing")
                primary.mouseExited(with: exit)
            } else {
                expect(!primary.glassSurface!.handlesNativeHover, "macOS 26 delegates hover to the button")
            }
            primary.isEnabled = false
            expect(!primary.glassSurface!.handlesNativeHover, "disabled glass does not handle hover")
            expect(effect.tintColor == nil && primary.glassSurface?.body.fillColor == .clear,
                   "disabled primary loses its tint and backing")
            if #available(macOS 27.0, *) { expect(!effect.effectIsInteractive, "disabled glass stays still") }
            primary.isEnabled = true
            expect(effect.tintColor != nil, "re-enabled primary restores tint")
        }

        let plainButton = makeTintButton("显示详情", target: nil, action: #selector(NSResponder.cancelOperation(_:)))
        let fallbackButton = makeIconButton("info.circle", tooltip: "详情", target: nil,
                                            action: #selector(NSResponder.cancelOperation(_:)))
        let fallback = GlassSurface(radius: 13)
        pinView(fallbackButton, in: fallback.body, horizontal: 0, vertical: 0)
        fallbackButton.glassSurface = fallback
        expect(!fallback.handlesNativeHover, "noninteractive glass delegates hover on any macOS")
        let opposite = NSAppearance(named: name == .aqua ? .darkAqua : .aqua)!
        appearance.performAsCurrentDrawingAppearance {
            let backdrop: CGFloat = name == .aqua ? 0.85 : 0.05
            let rest = compositeLuminance(Theme.hover, over: backdrop)
            let raised = compositeLuminance(Theme.hoverLifted, over: backdrop)
            expect(name == .aqua ? raised < rest : raised > rest,
                   "hover deepens light controls and brightens dark controls")
        }
        for button in [plainButton, fallbackButton] {
            button.appearance = appearance
            let rest = button.layer?.backgroundColor
            opposite.performAsCurrentDrawingAppearance { button.mouseEntered(with: enter) }
            appearance.performAsCurrentDrawingAppearance {
                expect(button.layer?.backgroundColor == Theme.hoverLifted.cgColor,
                       "hover uses the button appearance and the lifted color")
            }
            button.isEnabled = false
            expect(button.layer?.backgroundColor?.alpha == 0, "disabled button clears hover backing")
            button.isEnabled = true
            button.mouseExited(with: exit)
            expect(button.layer?.backgroundColor == rest, "mouse exit restores resting backing")
        }

        let form = ServerFormController(existing: nil, lockedHost: false, takenHosts: []) { _ in nil }
        let directory = RemoteDirPickerController(server: target.current!, mirrorRoot: target.config.workspaceMirrorRoot,
                                                    client: target.workspaceClient) { _, _ in }
        for (sheet, title) in [(form.window!, "保存"), (directory.window!, "创建镜像")] {
            sheet.appearance = appearance
            let surface = sheet.contentView as? NSVisualEffectView
            expect(surface?.material == .sheet && surface?.blendingMode == .behindWindow,
                   "sheet uses the native window material")
            let submit = uiDescendants(sheet.contentView!).compactMap { $0 as? NSButton }.first { $0.title == title }
            expect(submit?.keyEquivalent == "\r", "sheet keeps its keyboard submit action")
            if #available(macOS 26.0, *) {
                expect(submit?.bezelStyle == .glass, "sheet uses native glass buttons")
            }
        }

        appearance.performAsCurrentDrawingAppearance {
            for background in [NSColor.black, .white, Theme.hex(0xC35E83), Theme.hex(0x246BAA)] {
                let backdrop = luminance(background)
                let card = compositeLuminance(Theme.cardBG, over: backdrop)
                expect(contrast(luminance(.labelColor), card) >= 4.5, "primary text contrast on card")
                expect(contrast(luminance(Theme.mutedText), card) >= 4.5, "secondary text contrast on card")
                expect(contrast(luminance(Theme.menuOrange), card) >= 4.5, "warning text contrast on card")
                let strip = compositeLuminance(Theme.raisedBG, over: card)
                expect(contrast(luminance(.labelColor), strip) >= 4.5, "primary text contrast on inset quota strip")
                expect(contrast(luminance(Theme.mutedText), strip) >= 4.5, "secondary text contrast on inset quota strip")
                let primary = compositeLuminance(Theme.primaryBacking, over: backdrop)
                expect(contrast(1, primary) >= 5, "white title contrast on green glass backing")
                let hoveredPrimary = compositeLuminance(Theme.primaryHoverLifted, over: primary)
                expect(contrast(1, hoveredPrimary) >= 5, "white title contrast on fallback hover backing")
            }
        }
    }
    print("PASS: \(checks) Liquid Glass checks")
}

private func luminance(_ color: NSColor) -> CGFloat {
    let rgb = color.usingColorSpace(.sRGB)!
    func linear(_ c: CGFloat) -> CGFloat { c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4) }
    return 0.2126 * linear(rgb.redComponent) + 0.7152 * linear(rgb.greenComponent) + 0.0722 * linear(rgb.blueComponent)
}

private func compositeLuminance(_ overlay: NSColor, over background: CGFloat) -> CGFloat {
    luminance(overlay) * overlay.alphaComponent + background * (1 - overlay.alphaComponent)
}

private func contrast(_ a: CGFloat, _ b: CGFloat) -> CGFloat {
    (max(a, b) + 0.05) / (min(a, b) + 0.05)
}

func contrast(_ a: NSColor, _ b: NSColor) -> CGFloat {
    contrast(luminance(a), luminance(b))
}
