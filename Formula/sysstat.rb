class Sysstat < Formula
  desc "System monitor for macOS: menu bar, threshold alerts, 7-day per-app history"
  homepage "https://github.com/huulam29/SysStat"
  # The tag is the version in pyproject.toml (scripts/bump-version.sh sets both). CI creates the tag
  # when that version is merged to main, so this file needs no change after a release.
  url "https://github.com/huulam29/SysStat.git", tag: "v0.2.0"

  depends_on "uv" => :build
  depends_on :macos
  depends_on "python@3.14"

  def install
    libexec.install Dir["*"]
    cd libexec do
      # Build the virtualenv from the pinned lock file with Homebrew's Python (no Python downloads).
      with_env(
        UV_PYTHON:              formula_opt_bin("python@3.14")/"python3.14",
        UV_PYTHON_DOWNLOADS:    "never",
        UV_PROJECT_ENVIRONMENT: libexec/".venv",
        UV_CACHE_DIR:           buildpath/"uv-cache",
      ) do
        system "uv", "sync", "--frozen", "--no-dev", "--no-editable"
      end
    end
    # SYSSTAT_LAUNCHER: the stable opt path, so the login item survives `brew upgrade`.
    (bin/"sysstat").write_env_script libexec/"sysstat", SYSSTAT_LAUNCHER: opt_bin/"sysstat"
  end

  def caveats
    <<~EOS
      Open the dashboard:
        sysstat

      The menu bar app (alerts and history) is not started automatically.
      Start it, and turn on start at login, from the dashboard's "Menu bar" tab, or:
        sysstat start
        sysstat install-agent

      After `brew upgrade sysstat`, restart it to load the new version:
        sysstat stop && sysstat start

      Before `brew uninstall sysstat`, remove the login item:
        sysstat stop && sysstat uninstall-agent
      Settings and history stay in ~/.config/sysstat and
      ~/Library/Application Support/sysstat until you delete them.
    EOS
  end

  test do
    assert_match "sysstat #{version}", shell_output("#{bin}/sysstat --version")
    ENV["SYSSTAT_CONFIG_DIR"] = testpath/"config"
    assert_match "config.toml", shell_output("#{bin}/sysstat config")
  end
end
