# Homebrew formula for gofile-tool.
# Install with:  brew tap ifprogod/gofile-tool && brew install gofile-tool
class GofileTool < Formula
  desc "Verified file-transfer CLI, Python SDK and MCP server for gofile.io"
  homepage "https://ifprogod.github.io/gofile-tool/"
  url "https://files.pythonhosted.org/packages/32/fd/fc6c3f3e3b374976258d0724df2154d158418ad202af4734770c4edcfda6/gofile_tool-0.2.5.tar.gz"
  sha256 "14fb85240fc4b4803910a2fd7e49a7707d16cd02f5f2beea4cb872a4d0ec240b"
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
