-- Voice Drop: отключает звуковые HDMI/DisplayPort-выходы встроенной звуковой карты (PCI).
-- На ноутбуках Intel (SOF + i915) открытие HDMI-выхода иногда приводит к взаимоблокировке
-- в драйвере ядра, и после этого весь звук (и Voice Drop) зависает до перезагрузки.
-- Звук через док-станцию/USB и встроенные динамики, наушники и микрофон не затрагиваются.
-- Удалить правило: voice-drop-setup --hdmi-audio on   (WirePlumber 0.4)
rule = {
  matches = {
    {
      { "node.name", "matches", "alsa_output.pci-*" },
      { "device.profile.description", "matches", "HDMI*" },
    },
    {
      { "node.name", "matches", "alsa_output.pci-*hdmi*" },
    },
  },
  apply_properties = {
    ["node.disabled"] = true,
  },
}
table.insert(alsa_monitor.rules, rule)
