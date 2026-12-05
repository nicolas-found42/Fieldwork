// Fieldwork's cover is a small, synthetic contour map. The coordinates are art.
export function drawSurvey(canvas) {
  const context = canvas.getContext("2d");
  if (!context) return;
  const { width, height } = canvas;

  context.lineWidth = 1;
  context.strokeStyle = "#ad94b435";
  for (let y = 28; y < height; y += 32) {
    for (let x = 22; x < width; x += 32) {
      context.beginPath();
      context.moveTo(x - 2, y);
      context.lineTo(x + 2, y);
      context.moveTo(x, y - 2);
      context.lineTo(x, y + 2);
      context.stroke();
    }
  }

  for (let level = 0; level < 24; level++) {
    const radius = 17 + level * 11.5;
    context.strokeStyle = level % 5 === 0 ? "#dcb2d393" : "#bb8caf46";
    context.lineWidth = level % 5 === 0 ? 1.45 : 1;
    context.beginPath();
    for (let point = 0; point <= 180; point++) {
      const angle = point / 180 * 2 * Math.PI;
      const ripple = 1 + 0.18 * Math.sin(angle * 3 + level * 0.064)
        + 0.10 * Math.cos(angle * 5 - level * 0.11);
      const x = 350 - level * 2.3 + Math.cos(angle) * radius * ripple * 1.22;
      const y = 173 + level * 1.1 + Math.sin(angle) * radius * ripple * 0.79;
      if (point === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    }
    context.closePath();
    context.stroke();
  }

  context.strokeStyle = "#f2ad91";
  context.fillStyle = "#f2ad91";
  context.lineWidth = 1.4;
  context.beginPath();
  context.setLineDash([3, 5]);
  context.moveTo(139, 315);
  context.lineTo(232, 239);
  context.lineTo(294, 240);
  context.lineTo(350, 173);
  context.stroke();
  context.setLineDash([]);
  for (const [x, y, radius] of [[139, 315, 3], [232, 239, 2], [350, 173, 5]]) {
    context.beginPath();
    context.arc(x, y, radius, 0, 2 * Math.PI);
    context.fill();
  }
  context.beginPath();
  context.arc(350, 173, 12, 0, 2 * Math.PI);
  context.stroke();

  context.beginPath();
  context.moveTo(29, 44);
  context.lineTo(29, 22);
  context.lineTo(24, 30);
  context.moveTo(29, 22);
  context.lineTo(34, 30);
  context.stroke();
  context.font = "11px monospace";
  context.fillText("N", 26, 16);
}
