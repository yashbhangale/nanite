import QtQuick 2.0

Rectangle {
    color: "#121212"
    Column {
        anchors.centerIn: parent
        width: parent.width * 0.8
        spacing: 24
        Image {
            source: "logo.png"
            width: 120
            height: 120
            fillMode: Image.PreserveAspectFit
            anchors.horizontalCenter: parent.horizontalCenter
        }
        Text {
            text: "Installing Nanite OS"
            color: "white"
            font.pixelSize: 28
            font.bold: true
            anchors.horizontalCenter: parent.horizontalCenter
        }
        Text {
            text: "Don't navigate. Just ask."
            color: "#e0e0e0"
            font.pixelSize: 18
            anchors.horizontalCenter: parent.horizontalCenter
        }
    }
}
