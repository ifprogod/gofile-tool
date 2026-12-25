# Homebrew formula for gofile-tool.
# Install with:  brew tap ifprogod/gofile-tool && brew install gofile-tool
class GofileTool < Formula
  desc "Verified file-transfer CLI, Python SDK and MCP server for gofile.io"
  homepage "https://ifprogod.github.io/gofile-tool/"
  url "https://files.pythonhosted.org/packages/d3/77/bc04eec82dbdeecbc6d9c18cf5b0316be70996e6512459b8a1a555ad1eae/gofile_tool-0.2.6.tar.gz"
  sha256 "85579310fde83c45b7b2612198efa182bf379b7b274e090c4e5628e7fbf8393b"
  license "Apache-2.0"
  head "https://github.com/ifprogod/gofile-tool.git", branch: "main"

  depends_on "python@3.13"

  def install
    venv = virtualenv_create(libexec, "python3.13")
    system libexec/"bin/pip", "install", "--no-cache-dir", buildpath
    %w[gft gofile-tool gf gft-mcp gft-check-downloads].each do |name|
      bin.install_symlink libexec/"bin"/name
    end
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/gft --version")
  end
end
