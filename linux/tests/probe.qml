import QtQuick
import QtQuick.Controls
ApplicationWindow {
    visible: true
    width: 440
    height: 140
    title: "Input Source Pro Qt input test"
    TextField {
        id: input
        anchors.fill: parent
        anchors.margins: 20
        focus: true
        placeholderText: "자동 검증 전용 빈 입력란"
        onTextChanged: console.warn("ISP_TEXT:" + JSON.stringify(text))
    }
    Timer {
        interval: 150
        running: true
        repeat: true
        onTriggered: console.warn("ISP_TEXT:" + JSON.stringify(input.text))
    }
}
