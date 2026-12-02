locals {
  runtime      = "python3.11"
  architecture = "x86_64"
  handler      = "backend.handler.lambda_handler"
  ca_path      = "botocore/cacert.pem"

  direct_upload_limit_bytes = 50 * 1024 * 1024
  uncompressed_limit_bytes  = 250 * 1024 * 1024
  zip_exists                = fileexists(var.artifact.zip_path)
  zip_base64                = local.zip_exists ? filebase64(var.artifact.zip_path) : ""
  # Base64 groups four characters per three bytes, excluding trailing padding.
  zip_padding    = endswith(local.zip_base64, "==") ? 2 : (endswith(local.zip_base64, "=") ? 1 : 0)
  zip_size_bytes = length(local.zip_base64) * 3 / 4 - local.zip_padding
  zip_size_valid = (
    local.zip_size_bytes > 0 && local.zip_size_bytes <= local.direct_upload_limit_bytes &&
    local.zip_size_bytes == var.artifact.compressed_size_bytes
  )
  zip_sha256 = local.zip_size_valid ? filesha256(var.artifact.zip_path) : null

  manifest_path = "${dirname(var.artifact.zip_path)}/manifest.json"
  manifest      = local.zip_size_valid && local.zip_sha256 == var.artifact.sha256 ? try(jsondecode(file(local.manifest_path)), null) : null
  manifest_valid = try(
    local.manifest.git_revision == var.artifact.git_revision &&
    local.manifest.handler == local.handler &&
    local.manifest.target.runtime == local.runtime &&
    local.manifest.target.architecture == local.architecture &&
    local.manifest.ca.lambda_path == "/var/task/${local.ca_path}" &&
    local.manifest.zip.filename == basename(var.artifact.zip_path) &&
    local.manifest.zip.sha256 == var.artifact.sha256 &&
    local.manifest.zip.compressed_size_bytes == var.artifact.compressed_size_bytes &&
    local.manifest.zip.uncompressed_size_bytes == var.artifact.uncompressed_size_bytes &&
    var.artifact.uncompressed_size_bytes > 0 &&
    var.artifact.uncompressed_size_bytes <= local.uncompressed_limit_bytes,
    false
  )
}
