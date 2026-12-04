# tflint with the bundled Terraform ruleset. OpenTofu-only syntax
# (state encryption, import for_each) is fine: tflint parses HCL loosely.
config {
  call_module_type = "none"
}

plugin "terraform" {
  enabled = true
  preset  = "recommended"
}
