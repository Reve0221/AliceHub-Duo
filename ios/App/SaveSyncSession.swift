import UIKit

/// Syncs the running game's saves with the sync folder / WebDAV at launch, when
/// the app moves to the background and when the game ends. Only launch may pull.
/// Launch sync is bounded by a short deadline and can be skipped immediately so
/// slow or unreachable servers never block play.
enum SaveSyncSession {
    static let launchSyncTimeoutSeconds: TimeInterval = 10
    static let launchRequestTimeoutSeconds: TimeInterval = 5

    @MainActor private static var game: String?
    @MainActor private static var observers: [NSObjectProtocol] = []
    @MainActor private static var backgroundTask: BackgroundTask?
    @MainActor private static var activeLaunchSync: LaunchSync?

    private final class LaunchSync {
        let game: String
        let cancelHandle = SaveSyncCancelHandle()
        let onSyncStateChange: ((Bool) -> Void)?
        let ready: () -> Void
        var finished = false
        var deadlineWorkItem: DispatchWorkItem?

        init(game: String, onSyncStateChange: ((Bool) -> Void)?, ready: @escaping () -> Void) {
            self.game = game
            self.onSyncStateChange = onSyncStateChange
            self.ready = ready
        }
    }

    private final class BackgroundTask: @unchecked Sendable {
        private let lock = NSLock()
        private var id = UIBackgroundTaskIdentifier.invalid
        let cancelHandle = SaveSyncCancelHandle()

        @MainActor
        init() {
            let cancelHandle = self.cancelHandle
            let taskID = UIApplication.shared.beginBackgroundTask { [weak self] in
                cancelHandle.cancel()
                if Thread.isMainThread {
                    MainActor.assumeIsolated { self?.end() }
                } else {
                    DispatchQueue.main.async {
                        MainActor.assumeIsolated { self?.end() }
                    }
                }
            }
            lock.lock()
            id = taskID
            lock.unlock()
        }

        @MainActor
        func cancel() {
            cancelHandle.cancel()
            end()
        }

        @MainActor
        func end() {
            lock.lock()
            let current = id
            id = .invalid
            lock.unlock()
            guard current != .invalid else { return }
            UIApplication.shared.endBackgroundTask(current)
        }
    }

    @MainActor
    static func needsSync(for game: String) -> Bool {
        if SaveSyncFolder.isConfigured { return true }
        let webdav = WebDavSaveSync.loadConfig()
        return webdav.isAutoSyncActive && webdav.shouldSync(game: game)
    }

    @MainActor
    private static func completeLaunchSync(_ launch: LaunchSync, cancel: Bool) {
        guard !launch.finished else { return }
        launch.finished = true
        launch.deadlineWorkItem?.cancel()
        launch.deadlineWorkItem = nil
        if activeLaunchSync === launch {
            activeLaunchSync = nil
        }
        if cancel {
            launch.cancelHandle.cancel()
        }
        launch.onSyncStateChange?(false)
        observe(launch.game)
        launch.ready()
    }

    @MainActor
    static func skipLaunchSync() {
        guard let launch = activeLaunchSync else { return }
        completeLaunchSync(launch, cancel: true)
    }

    static func begin(game: String, onSyncStateChange: ((Bool) -> Void)? = nil, ready: @escaping () -> Void) {
        let startOnMain = {
            MainActor.assumeIsolated {
                // Cancel any lingering background/exit upload so it cannot head-of-line block launch.
                backgroundTask?.cancel()
                backgroundTask = nil
                if let previous = activeLaunchSync {
                    previous.deadlineWorkItem?.cancel()
                    previous.deadlineWorkItem = nil
                    previous.finished = true
                    previous.cancelHandle.cancel()
                    activeLaunchSync = nil
                }

                guard needsSync(for: game) else {
                    onSyncStateChange?(false)
                    observe(game)
                    ready()
                    return
                }

                let launch = LaunchSync(game: game, onSyncStateChange: onSyncStateChange, ready: ready)
                activeLaunchSync = launch
                onSyncStateChange?(true)

                let deadline = DispatchWorkItem {
                    MainActor.assumeIsolated {
                        completeLaunchSync(launch, cancel: true)
                    }
                }
                launch.deadlineWorkItem = deadline
                DispatchQueue.main.asyncAfter(deadline: .now() + launchSyncTimeoutSeconds, execute: deadline)

                let cancelHandle = launch.cancelHandle
                SaveSyncFolder.enqueue {
                    run(game, "launch", mode: .twoWay, timeout: launchRequestTimeoutSeconds, cancelHandle: cancelHandle)
                    DispatchQueue.main.async {
                        MainActor.assumeIsolated {
                            completeLaunchSync(launch, cancel: false)
                        }
                    }
                }
            }
        }
        if Thread.isMainThread {
            startOnMain()
        } else {
            DispatchQueue.main.async(execute: startOnMain)
        }
    }

    @MainActor
    private static func removeObservers() {
        for observer in observers { NotificationCenter.default.removeObserver(observer) }
        observers.removeAll()
    }

    @MainActor
    private static func observe(_ game: String) {
        removeObservers()
        let webdav = WebDavSaveSync.loadConfig()
        guard SaveSyncFolder.isConfigured || (webdav.isAutoSyncActive && webdav.shouldSync(game: game)) else { return }
        Self.game = game
        let notifications = NotificationCenter.default
        observers.append(notifications.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated {
                backgroundTask?.cancel()
                let task = BackgroundTask()
                backgroundTask = task
                let cancelHandle = task.cancelHandle
                SaveSyncFolder.enqueue {
                    run(game, "background", mode: .uploadOnly, timeout: 10, cancelHandle: cancelHandle)
                    DispatchQueue.main.async {
                        MainActor.assumeIsolated {
                            task.end()
                            if backgroundTask === task { backgroundTask = nil }
                        }
                    }
                }
            }
        })
        for name in [UIApplication.willEnterForegroundNotification, UIApplication.didBecomeActiveNotification] {
            observers.append(notifications.addObserver(forName: name, object: nil, queue: .main) { _ in
                MainActor.assumeIsolated {
                    backgroundTask?.cancel()
                    backgroundTask = nil
                }
            })
        }
    }

    @MainActor
    static func end() {
        removeObservers()
        backgroundTask?.cancel()
        backgroundTask = nil
        guard let game else { return }
        Self.game = nil
        let task = BackgroundTask()
        backgroundTask = task
        let cancelHandle = task.cancelHandle
        SaveSyncFolder.enqueue {
            run(game, "exit", mode: .uploadOnly, timeout: 10, cancelHandle: cancelHandle)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    task.end()
                    if backgroundTask === task { backgroundTask = nil }
                }
            }
        }
    }

    private static func run(_ game: String, _ reason: String, mode: SaveSync.Mode,
                            timeout: TimeInterval = 10,
                            cancelHandle: SaveSyncCancelHandle? = nil) {
        let isCancelled: () -> Bool = { cancelHandle?.isCancelled ?? false }
        do {
            if let summary = try SaveSyncFolder.sync(game: game, mode: mode, isCancelled: isCancelled, cancelHandle: cancelHandle) {
                print("Save sync (\(reason)): pulled \(summary.pulled), pushed \(summary.pushed), conflicts \(summary.conflicts), skipped \(summary.skipped)")
            }
        } catch {
            print("Save sync (\(reason)) failed: \(error.localizedDescription)")
        }
        let webdav = WebDavSaveSync.loadConfig()
        if webdav.isAutoSyncActive && webdav.shouldSync(game: game) && !isCancelled() {
            do {
                let summary = try WebDavSaveSync.sync(
                    game: game,
                    mode: mode,
                    configOverride: webdav,
                    timeout: timeout,
                    cancelHandle: cancelHandle,
                    isCancelled: isCancelled
                )
                print("WebDAV sync (\(reason)): pulled \(summary.pulled), pushed \(summary.pushed), conflicts \(summary.conflicts), skipped \(summary.skipped)")
            } catch {
                print("WebDAV sync (\(reason)) failed: \(error.localizedDescription)")
            }
        }
    }
}
