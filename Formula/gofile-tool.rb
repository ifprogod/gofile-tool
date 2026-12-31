# Homebrew formula for gofile-tool.
# Install with:  brew tap ifprogod/gofile-tool && brew install gofile-tool
class GofileTool < Formula
  desc "Verified file-transfer CLI, Python SDK and MCP server for gofile.io"
  homepage "https://ifprogod.github.io/gofile-tool/"
  url "https://files.pythonhosted.org/packages/1a/ae/c3863b49509b66ef25e8347167177973276a249bcc43d8cf8501a163c3bb/gofile_tool-0.2.8.tar.gz"
  sha256 "f4fee562e1d08df72f18c054e383f0dbbb8569317767afb178e6bd341d251010"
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
