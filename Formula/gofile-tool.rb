# Homebrew formula for gofile-tool.
# Install with:  brew tap ifprogod/gofile-tool && brew install gofile-tool
class GofileTool < Formula
  desc "Verified file-transfer CLI, Python SDK and MCP server for gofile.io"
  homepage "https://ifprogod.github.io/gofile-tool/"
  url "https://files.pythonhosted.org/packages/c1/f7/dbeed09c9a51ebdc3d78785465192765781948fe4f690d5657a880a91f35/gofile_tool-0.2.7.tar.gz"
  sha256 "2a72042d2cf5ad9c3dbff38fb773d70d27eb78a229e0643e0ac915f7489103dd"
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
