// See clients/docs/frida-telegram-capture.md
Java.perform(function () {
  Process.enumerateModules().filter(function (m) {
    return /audio|aaudio|tgcall|jingle|webrtc|opensles/i.test(m.name);
  }).forEach(function (m) {
    console.log(m.name, m.base, m.size);
  });
});
