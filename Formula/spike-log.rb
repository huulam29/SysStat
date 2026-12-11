class SpikeLog < Formula
  desc "System monitor for macOS: menu bar, threshold alerts, 7-day per-app history"
  homepage "https://github.com/huulam29/SysStat"
  url "https://github.com/huulam29/SysStat.git", tag: "v0.2.0"

  depends_on "uv" => :build
  depends_on :macos
  depends_on "python@3.14"

  def install
    libexec.install Dir["*"]
    cd libexec do
      with_env(
        UV_PYTHON:              formula_opt_bin("python@3.14")/"python3.14",
        UV_PYTHON_DOWNLOADS:    "never",
        UV_PROJECT_ENVIRONMENT: libexec/".venv",
        UV_CACHE_DIR:           buildpath/"uv-cache",
      ) do
        system "uv", "sync", "--frozen", "--no-dev", "--no-editable"
      end
    end
    (bin/"spike-log").write_env_script libexec/"spike-log", SPIKE_LOG_LAUNCHER: opt_bin/"spike-log"
  end

  def caveats
    <<~EOS
      Open the dashboard:
        spike-log

      Coming from sysstat? Run spike-log once: it moves your settings, history
      and start at login over from sysstat, and stops the old menu bar app.

      The menu bar app (alerts and history) is not started automatically.
      Start it, and turn on start at login, from the dashboard's "Menu bar" tab, or:
        spike-log start
        spike-log install-agent

      After `brew upgrade spike-log`, restart it to load the new version:
        spike-log stop && spike-log start

      Before `brew uninstall spike-log`, remove the login item:
        spike-log stop && spike-log uninstall-agent
      Settings and history stay in ~/.config/spike-log and
      ~/Library/Application Support/spike-log until you delete them.
    EOS
  end

  test do
    assert_match "spike-log #{version}", shell_output("#{bin}/spike-log --version")
    ENV["SPIKE_LOG_CONFIG_DIR"] = testpath/"config"
    assert_match "config.toml", shell_output("#{bin}/spike-log config")
  end
end
