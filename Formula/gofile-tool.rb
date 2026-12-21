# Homebrew formula for gofile-tool.
# Install with:  brew tap ifprogod/gofile-tool && brew install gofile-tool
class GofileTool < Formula
  desc "Verified file-transfer CLI, Python SDK and MCP server for gofile.io"
  homepage "https://ifprogod.github.io/gofile-tool/"
  url "https://files.pythonhosted.org/packages/22/46/13ba2b7b5fcacb115fe3f1278e469b911e667c3830bcc5d498a72879d32b/gofile_tool-0.2.4.tar.gz"
  sha256 "ae90282569ec4e30b980cc069689942395efbbf46935bf5e67329e04fcacc0f9"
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
