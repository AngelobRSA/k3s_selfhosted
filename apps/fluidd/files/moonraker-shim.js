// Fills two gaps in the K1C 2025's Moonraker clone (nexusp v0.1.1), in the browser.
// - No `webcam` component, so a camera added in the UI is gone after a refresh.
//   Adds it to server.info and answers server.webcams.* with the camera below.
// - server.database.list fails, which shows a red error on every page load.
// Delete this if a firmware update implements them.
(() => {
  const camera = {
    uid: 'k1c-camera',
    name: 'K1C',
    location: 'printer',
    service: 'iframe',
    enabled: true,
    icon: 'mdiWebcam',
    target_fps: 15,
    target_fps_idle: 5,
    stream_url: '/k1c/camera.html',
    snapshot_url: '',
    flip_horizontal: false,
    flip_vertical: false,
    rotation: 0,
    aspect_ratio: '16:9',
    extra_data: {},
    source: 'config'
  }

  const answers = {
    'server.webcams.list': { webcams: [camera] },
    'server.webcams.post_item': { webcam: camera },
    'server.webcams.delete_item': { webcam: camera },
    'server.database.list': { namespaces: ['fluidd', 'webcams'], backups: [] }
  }

  const addComponent = event => {
    if (typeof event.data !== 'string' || !event.data.includes('"failed_components"')) return event
    const message = JSON.parse(event.data)
    const components = message.result?.components
    if (!Array.isArray(components) || components.includes('webcam')) return event
    components.push('webcam')
    return new MessageEvent('message', { data: JSON.stringify(message) })
  }

  window.WebSocket = class extends WebSocket {
    set onmessage(handler) {
      super.onmessage = handler && (event => handler.call(this, addComponent(event)))
    }

    get onmessage() {
      return super.onmessage
    }

    send(data) {
      const { id, method } = typeof data === 'string' ? JSON.parse(data) : {}
      if (!Object.hasOwn(answers, method)) return super.send(data)
      const reply = JSON.stringify({ jsonrpc: '2.0', id, result: answers[method] })
      setTimeout(() => this.dispatchEvent(new MessageEvent('message', { data: reply })))
    }
  }
})()
