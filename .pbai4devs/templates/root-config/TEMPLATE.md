---
description: Templates for the shared configuration files at the root.
status: template
---

# Root configuration

Copy them only during the configuration phase, and preserve existing decisions:

| Template | Destination | Adjust when |
| --- | --- | --- |
| [EditorConfig][editor] | `.editorconfig` | Formatting changes. |
| [Git attributes][attributes] | `.gitattributes` | Text/binary handling changes. |
| [Environment](env.example.template) | `.env.example` | Configuration changes. |

Use the [gitignore](../gitignore/TEMPLATE.md) and the
[local environment](../local-environment/TEMPLATE.md) for the other files.
Version examples without credentials; document variables, whether they are
required and their real default values. Test that setup works from the example.

[editor]: editorconfig.template
[attributes]: gitattributes.template
