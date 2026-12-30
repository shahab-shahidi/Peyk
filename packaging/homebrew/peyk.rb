cask "peyk" do
  arch arm: "arm64", intel: "x86_64"

  version "1.0.31"
  sha256 :no_check

  url "https://github.com/shahab-shahidi/Peyk/releases/download/v#{version}/Peyk-#{version}-macOS-#{arch}.dmg"
  name "Peyk"
  desc "Modern, fast, private desktop email client with calendar and AI assistant"
  homepage "https://github.com/shahab-shahidi/Peyk"

  app "Peyk.app"

  zap trash: [
    "~/Library/Application Support/Peyk",
  ]
end
