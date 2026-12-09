"use strict";

(() => {
    const byId = id => document.getElementById(id);
    const form = byId("space-form");
    const savedField = byId("spatial-data");
    const saved = JSON.parse(savedField.value);
    const draftKey = "virtus-spatial-draft";
    let model = saved;
    try {
        if (form.dataset.restoreDraft === "1") {
            const draft = JSON.parse(sessionStorage.getItem(draftKey));
            if (draft?.version === saved.version) model = draft;
        } else {
            sessionStorage.removeItem(draftKey);
        }
    } catch {
        // The editor still works when browser storage is blocked.
    }
    const catalog = JSON.parse(byId("spatial-catalog").value);
    const floorCanvas = byId("floor-view");
    const viewCanvas = byId("perspective-view");
    const fields = ["x", "y", "z", "width", "depth", "height", "rotation"];
    const fills = {
        desk: "#647c8c", corner_desk: "#647c8c", corner_desk_right: "#647c8c", table: "#ad7c57",
        chair: "#717e5d", computer: "#3f525d", bed: "#7c9bc0", sofa: "#7ea58b",
        armchair: "#a97a83", shelf: "#b7815a", book: "#ba654d",
        television: "#435462", fitness: "#867bb3", door: "#b78457", window: "#8fc4d7",
        picture_window: "#63aac4", balanced_flue_heater: "#d3b8a0", lamp: "#e6b463",
        plant: "#628b65", other: "#b28d77",
    };
    const grid = 25;
    const state = {selected: null, mode: "select", outline: [], yaw: -.62, margin: 0, drag: null};
    let floorBounds, camera, hits = [];

    const setStatus = message => { byId("space-status").textContent = message; };
    const snap = value => Math.max(-3000, Math.min(3000, Math.round(value / grid) * grid));
    const makeId = () => crypto.randomUUID();
    const selected = () => [...model.rooms, ...model.objects].find(item => item.id === state.selected);
    const isRoom = item => Boolean(item?.outline);

    function projectFootprint(item, outline) {
        const [x, y] = item.position;
        const [width, depth] = item.size;
        const angle = item.rotation * Math.PI / 180;
        const cos = Math.cos(angle), sin = Math.sin(angle);
        return outline.map(([a, b]) => {
            const u = (a - .5) * width, v = (b - .5) * depth;
            return [x + u * cos - v * sin, y + u * sin + v * cos];
        });
    }

    function footprint(item) {
        return projectFootprint(item, catalog.objects[item.type].footprint);
    }

    function boxCorners(item, [left, front, bottom, right, back, top] = [0, 0, 0, 1, 1, 1]) {
        const z = item.position[2], height = item.size[2];
        const corners = projectFootprint(item, [[left, front], [right, front], [right, back], [left, back]]);
        return [...corners.map(([x, y]) => [x, y, z + height * bottom]),
                ...corners.map(([x, y]) => [x, y, z + height * top])];
    }

    // The display uses proportions within each object's measured bounding box.
    const legs = top => [[.07, .08], [.84, .08], [.07, .83], [.84, .83]]
        .map(([x, y]) => [x, y, 0, x + .09, y + .09, top]);
    const table = [...legs(.9), [0, 0, .9, 1, 1, 1]];
    const drawerUnit = [
        [.69, .05, 0, .97, .85, .92],
        ...[.24, .48, .72].map(z => [.77, .85, z, .89, .89, z + .04, "#263e4b"]),
    ];
    const glassWindow = dividers => [
        [0, .22, 0, 1, .78, 1, "rgba(125, 195, 216, .46)"],
        ...[0, ...dividers, .97].map(x => [x, 0, 0, x + .03, 1, 1, "#456977"]),
        [0, 0, 0, 1, 1, .04, "#456977"], [0, 0, .96, 1, 1, 1, "#456977"],
    ];
    const corner = (type, right) => {
        const ratio = catalog.objects[type].return_width_ratio;
        const [left, end] = right ? [1 - ratio, 1] : [0, ratio];
        return [
            [.08, .12, 0, .15, .22, .92], [.86, .12, 0, .93, .22, .92],
            [left + .05, .85, 0, left + .13, .95, .92], [0, 0, .92, 1, ratio, 1],
            [left, ratio, .92, end, 1, 1],
        ];
    };
    const furniture = {
        table,
        desk: [[.06, .06, 0, .14, .9, .92], [.13, .04, .36, .69, .12, .92],
               ...drawerUnit, [0, 0, .92, 1, 1, 1]],
        corner_desk: corner("corner_desk", false),
        corner_desk_right: corner("corner_desk_right", true),
        chair: [...legs(.5), [0, 0, .5, 1, 1, .59], [0, 0, .59, 1, .16, 1]],
        bed: [[0, 0, 0, 1, 1, .45], [.03, .04, .45, .97, 1, .82], [0, 0, .45, 1, .07, 1]],
        sofa: [[.1, 0, .17, .9, 1, .56], [.1, 0, .56, .9, .24, 1],
               [0, 0, 0, .13, 1, .72], [.87, 0, 0, 1, 1, .72]],
        armchair: [[.08, .08, 0, .92, .92, .38], [.15, .15, .38, .85, 1, .51, "#c998a1"],
                   [.12, 0, .44, .88, .27, 1], [0, .19, .15, .18, .96, .7], [.82, .19, .15, 1, .96, .7]],
        computer: [[0, .12, .16, 1, .38, 1], [.4, .18, .03, .6, .32, .18], [.18, 0, 0, .82, 1, .05]],
        shelf: [[0, 0, 0, .08, 1, 1], [.92, 0, 0, 1, 1, 1],
                ...[0, .32, .65, .95].map(z => [0, 0, z, 1, 1, z + .05])],
        window: glassWindow([.485]),
        picture_window: glassWindow([.31, .64]),
        balanced_flue_heater: [[0, 0, 0, 1, 1, .91], [.05, .08, .91, .95, .92, 1, "#f0dbc8"],
                               ...[.26, .40, .54, .68].map(z => [.13, .985, z, .87, 1, z + .035, "#675448"])],
    };

    function bounds(points) {
        const xs = points.map(point => point[0]), ys = points.map(point => point[1]);
        return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    }

    function fitFloor() {
        const vertices = model.rooms.flatMap(room => room.outline).concat(model.objects.flatMap(footprint));
        const [x1, y1, x2, y2] = bounds([[0, 0], [600, 420], ...vertices]);
        const pad = 60 + state.margin;
        floorBounds = [x1 - pad, y1 - pad, x2 + pad, y2 + pad];
    }

    function makeProjection(canvas, range, padding) {
        const [x1, y1, x2, y2] = range;
        const scale = Math.min((canvas.width - 2 * padding) / Math.max(1, x2 - x1),
                               (canvas.height - 2 * padding) / Math.max(1, y2 - y1));
        const x = (canvas.width - scale * (x2 + x1)) / 2;
        const y = (canvas.height - scale * (y2 + y1)) / 2;
        return {scale, forward: (u, v) => [x + scale * u, y + scale * v],
                back: (u, v) => [(u - x) / scale, (v - y) / scale]};
    }

    function pointer(event, canvas) {
        const box = canvas.getBoundingClientRect();
        return [(event.clientX - box.left) * canvas.width / box.width,
                (event.clientY - box.top) * canvas.height / box.height];
    }

    function path(context, points, close = true) {
        context.beginPath();
        points.forEach(([x, y], index) => index ? context.lineTo(x, y) : context.moveTo(x, y));
        if (close) context.closePath();
    }

    function polygon(context, points, fill, stroke, width = 1) {
        path(context, points);
        context.fillStyle = fill;
        context.fill();
        context.lineWidth = width;
        context.strokeStyle = stroke;
        context.stroke();
    }

    function drawFloor() {
        const ctx = floorCanvas.getContext("2d");
        const project = makeProjection(floorCanvas, floorBounds, 24);
        const point = ([x, y]) => project.forward(x, y);
        ctx.clearRect(0, 0, floorCanvas.width, floorCanvas.height);
        const [x0, y0, x1, y1] = floorBounds;
        ctx.lineWidth = 1;
        const spacing = project.scale * grid < 9 ? grid * 4 : grid;
        for (let x = Math.ceil(x0 / spacing) * spacing; x <= x1; x += spacing) {
            ctx.strokeStyle = x % 100 === 0 ? "#c8d3cc" : "#e1e7df";
            path(ctx, [point([x, y0]), point([x, y1])], false);
            ctx.stroke();
        }
        for (let y = Math.ceil(y0 / spacing) * spacing; y <= y1; y += spacing) {
            ctx.strokeStyle = y % 100 === 0 ? "#c8d3cc" : "#e1e7df";
            path(ctx, [point([x0, y]), point([x1, y])], false);
            ctx.stroke();
        }
        ctx.font = "13px sans-serif";
        for (const room of model.rooms) {
            const vertices = room.outline.map(point);
            polygon(ctx, vertices, room.id === state.selected ? "#dce9da" : "rgba(230, 235, 223, .48)", "#567266", 2);
            const [left, top] = bounds(vertices);
            ctx.fillStyle = "#2b493b";
            ctx.fillText(room.label, left + 7, top + 17, 180);
        }
        for (const item of model.objects) {
            const vertices = footprint(item).map(point);
            polygon(ctx, vertices, fills[item.type], item.id === state.selected ? "#152f26" : "#645949",
                    item.id === state.selected ? 3 : 1);
            if (item.type === "desk") {
                path(ctx, projectFootprint(item, [[.69, .08], [.69, .92]]).map(point), false);
                ctx.strokeStyle = "#e3eced";
                ctx.setLineDash([3, 3]);
                ctx.stroke();
                ctx.setLineDash([]);
            }
            const [x, y] = point(footprint(item)[0]);
            ctx.fillStyle = "#24372e";
            ctx.fillText(item.label, x + 4, y - 8, 155);
        }
        if (state.outline.length) {
            const vertices = state.outline.map(point);
            ctx.strokeStyle = "#b16e30";
            ctx.lineWidth = 2;
            path(ctx, vertices, false);
            ctx.stroke();
            for (const [x, y] of vertices) {
                ctx.fillStyle = "#b16e30";
                ctx.fillRect(x - 3, y - 3, 6, 6);
            }
        }
    }

    function drawScene() {
        const ctx = viewCanvas.getContext("2d");
        ctx.clearRect(0, 0, viewCanvas.width, viewCanvas.height);
        const sin = Math.sin(state.yaw), cos = Math.cos(state.yaw);
        const rotate = ([x, y, z]) => [x * cos - y * sin, (x * sin + y * cos) * .52 - z * .83];
        const depth = ([x, y, z]) => x * sin + y * cos + z * .65;
        const mesh = [];
        const ground = [];
        const average = vertices => vertices.reduce((total, point) => total + depth(point), 0) / vertices.length;
        for (const room of model.rooms) {
            const floor = room.outline.map(([x, y]) => [x, y, 0]);
            ground.push(floor);
            const center = average(floor);
            floor.forEach((a, index) => {
                const b = floor[(index + 1) % floor.length];
                const front = average([a, b]) > center;
                const height = front ? Math.min(28, room.height) : room.height;
                mesh.push({vertices: [a, b, [b[0], b[1], height], [a[0], a[1], height]],
                           fill: front ? "#aeb9a9" : "rgba(222, 229, 220, .78)", wall: true});
            });
        }
        for (const item of model.objects) {
            for (const part of furniture[item.type] || [undefined]) {
                const points = boxCorners(item, part);
                const faces = [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7], [4, 5, 6, 7]];
                for (const indexes of faces) {
                    mesh.push({vertices: indexes.map(index => points[index]), fill: part?.[6] || fills[item.type], item});
                }
            }
        }
        if (!state.drag || state.drag.canvas !== viewCanvas) {
            const vertices = [...ground.flat(), ...mesh.flatMap(face => face.vertices)];
            const extent = vertices.length ? bounds(vertices.map(rotate)) : bounds([[0, 0], [500, 270]]);
            camera = {projection: makeProjection(viewCanvas, extent, 38), sin, cos};
        }
        const project = vertices => vertices.map(vertex => camera.projection.forward(...rotate(vertex)));
        for (const floor of ground) polygon(ctx, project(floor), "#e0e8d9", "#63796a");
        hits = [];
        for (const face of mesh) face.depth = average(face.vertices);
        mesh.sort((a, b) => a.depth - b.depth);
        for (const face of mesh) {
            const vertices = project(face.vertices);
            const active = face.item?.id === state.selected;
            polygon(ctx, vertices, face.fill, active ? "#192e25" : face.wall ? "#82958a" : "#585c4e", active ? 2 : 1);
            if (face.item) hits.push({id: face.item.id, vertices});
        }
        if (!mesh.length) {
            ctx.font = "17px sans-serif";
            ctx.fillStyle = "#55695d";
            ctx.fillText("Dibujá un ambiente para verlo en 3D.", 45, 70);
        }
    }

    function inside(vertices, [x, y]) {
        let result = false;
        vertices.forEach(([a, b], index) => {
            const [c, d] = vertices[(index + 1) % vertices.length];
            if ((b > y) !== (d > y) && x < ((c - a) * (y - b)) / (d - b) + a) result = !result;
        });
        return result;
    }

    function wallPlacement(item, [x, y]) {
        let nearest = null;
        for (const room of model.rooms) {
            room.outline.forEach(([a, b], index) => {
                const [endX, endY] = room.outline[(index + 1) % room.outline.length];
                const dx = endX - a, dy = endY - b;
                const length = Math.hypot(dx, dy);
                if (length < item.size[0]) return;
                const inset = item.size[0] / (2 * length);
                const t = Math.max(inset, Math.min(1 - inset, ((x - a) * dx + (y - b) * dy) / length ** 2));
                const px = a + t * dx, py = b + t * dy;
                const distance = Math.hypot(x - px, y - py);
                if (distance > 45 || (nearest && distance >= nearest.distance)) return;
                let angle = Math.atan2(dy, dx);
                const normal = [-dy / length, dx / length];
                if (!inside(room.outline, [px + normal[0], py + normal[1]])) angle += Math.PI;
                const offset = item.type === "balanced_flue_heater" ? item.size[1] / 2 : 0;
                nearest = {distance, x: Math.round(px - Math.sin(angle) * offset),
                           y: Math.round(py + Math.cos(angle) * offset),
                           rotation: (Math.round(angle * 180 / Math.PI) + 360) % 360};
            });
        }
        if (nearest) {
            item.position[0] = nearest.x;
            item.position[1] = nearest.y;
            item.rotation = nearest.rotation;
        }
    }

    function draw() {
        drawFloor();
        drawScene();
    }

    function syncInspector() {
        const dropdown = byId("selection");
        dropdown.replaceChildren(new Option("Elegí un ambiente u objeto", ""));
        for (const item of [...model.rooms, ...model.objects]) dropdown.add(new Option(item.label, item.id));
        const item = selected();
        dropdown.value = item?.id || "";
        byId("element-fields").hidden = !item;
        if (!item) return;
        byId("element-label").value = item.label;
        byId("room-fields").hidden = !isRoom(item);
        byId("object-fields").hidden = isRoom(item);
        if (isRoom(item)) {
            byId("room-type").value = item.type;
            byId("room-height").value = item.height;
            const vertices = byId("room-vertices");
            vertices.replaceChildren();
            item.outline.forEach((point, index) => {
                const group = document.createElement("div");
                point.forEach((value, axis) => {
                    const label = document.createElement("label");
                    const input = document.createElement("input");
                    label.textContent = `Vértice ${index + 1} · ${axis ? "Y" : "X"} (cm)`;
                    Object.assign(input, {type: "number", min: -3000, max: 3000, step: 1, value});
                    input.addEventListener("change", () => {
                        if (!input.validity.valid || !input.value) {
                            input.value = point[axis];
                            return;
                        }
                        point[axis] = Number(input.value);
                        fitFloor();
                        draw();
                    });
                    label.append(input);
                    group.append(label);
                });
                vertices.append(group);
            });
        } else {
            const values = [...item.position, ...item.size, item.rotation];
            fields.forEach((field, index) => { byId(field).value = values[index]; });
        }
    }

    function select(id) {
        state.selected = id;
        syncInspector();
        draw();
    }

    function createRoom(outline) {
        const item = {id: makeId(), type: "other", label: `Ambiente ${model.rooms.length + 1}`, outline, height: 250};
        model.rooms.push(item);
        fitFloor();
        select(item.id);
    }

    function changeMode(mode) {
        state.mode = mode;
        state.outline = [];
        byId("drawing-tools").hidden = mode !== "draw";
        const wallObject = catalog.objects[byId("palette").value].mount === "wall";
        setStatus(mode === "draw" ? "Marcá las esquinas en el plano y cerrá el contorno."
            : mode === "place" && wallObject ? "Tocá cerca de una pared para alinear el objeto."
            : mode === "place" ? "Tocá el lugar del objeto en el plano."
            : "Seleccioná un elemento para moverlo o cambiar sus medidas.");
        draw();
    }

    function startDrag(event, canvas, item) {
        if (!item || isRoom(item)) return;
        state.drag = {canvas, item, start: pointer(event, canvas), original: item.position.slice()};
        canvas.setPointerCapture(event.pointerId);
    }

    floorCanvas.addEventListener("pointerdown", event => {
        const raw = makeProjection(floorCanvas, floorBounds, 24).back(...pointer(event, floorCanvas));
        const [x, y] = raw.map(snap);
        if (state.mode === "draw") {
            if (state.outline.length < 30 && !state.outline.some(point => point[0] === x && point[1] === y)) {
                state.outline.push([x, y]);
                draw();
            }
            return;
        }
        if (state.mode === "place") {
            const type = byId("palette").value;
            const definition = catalog.objects[type];
            const item = {id: makeId(), type, label: definition.label,
                          position: [x, y, definition.base_height], size: definition.size.slice(), rotation: 0};
            if (model.objects.length >= 160) return setStatus("El plano admite hasta 160 objetos.");
            if (definition.mount === "wall") wallPlacement(item, raw);
            model.objects.push(item);
            changeMode("select");
            select(item.id);
            return;
        }
        const item = model.objects.slice().reverse().find(object => inside(footprint(object), raw))
            || model.rooms.find(room => inside(room.outline, raw));
        select(item?.id);
        startDrag(event, floorCanvas, item);
    });

    viewCanvas.addEventListener("pointerdown", event => {
        if (state.mode !== "select") return;
        const raw = pointer(event, viewCanvas);
        const face = hits.slice().reverse().find(item => inside(item.vertices, raw));
        const item = model.objects.find(object => object.id === face?.id);
        select(item?.id);
        startDrag(event, viewCanvas, item);
    });

    for (const canvas of [floorCanvas, viewCanvas]) {
        canvas.addEventListener("pointermove", event => {
            if (state.drag?.canvas !== canvas) return;
            const {item, start, original} = state.drag;
            const [x, y] = pointer(event, canvas);
            let dx = x - start[0], dy = y - start[1];
            if (canvas === floorCanvas) {
                const {scale} = makeProjection(floorCanvas, floorBounds, 24);
                dx /= scale;
                dy /= scale;
            } else {
                const {sin, cos, projection} = camera;
                const u = dx / projection.scale, v = dy / (projection.scale * .52);
                dx = u * cos + v * sin;
                dy = -u * sin + v * cos;
            }
            item.position = [snap(original[0] + dx), snap(original[1] + dy), original[2]];
            byId("x").value = item.position[0];
            byId("y").value = item.position[1];
            draw();
        });
        canvas.addEventListener("lostpointercapture", () => {
            if (state.drag?.canvas === canvas) {
                state.drag = null;
                draw();
            }
        });
    }

    byId("draw-room").onclick = () => {
        if (model.rooms.length >= 24) return setStatus("El plano admite hasta 24 ambientes.");
        changeMode("draw");
    };
    byId("undo-point").onclick = () => { state.outline.pop(); draw(); };
    byId("cancel-drawing").onclick = () => changeMode("select");
    byId("finish-room").onclick = () => {
        if (state.outline.length < 3) return setStatus("Marcá al menos tres vértices.");
        createRoom(state.outline.slice());
        changeMode("select");
    };
    byId("default-room").onclick = () => {
        if (model.rooms.length >= 24) return setStatus("El plano admite hasta 24 ambientes.");
        const x = model.rooms.length ? Math.max(...model.rooms.flatMap(room => room.outline.map(point => point[0]))) + 25 : 0;
        if (x + 350 > 3000) return setStatus("Dibujá el próximo ambiente en un área libre.");
        createRoom([[x, 0], [x + 350, 0], [x + 350, 300], [x, 300]]);
        changeMode("select");
    };
    byId("add-object").onclick = () => changeMode("place");
    byId("palette").onchange = () => { if (state.mode === "place") changeMode("place"); };
    byId("rotate-left").onclick = () => { state.yaw -= Math.PI / 8; drawScene(); };
    byId("rotate-right").onclick = () => { state.yaw += Math.PI / 8; drawScene(); };
    byId("expand-plan").onclick = () => { state.margin += 200; fitFloor(); draw(); };
    byId("selection").onchange = event => select(event.target.value);
    byId("element-label").onchange = event => {
        if (!selected()) return;
        const label = event.target.value.trim();
        if (label) selected().label = label;
        syncInspector();
        draw();
    };
    byId("room-type").onchange = event => {
        if (isRoom(selected())) selected().type = event.target.value;
    };
    byId("room-height").onchange = event => {
        if (isRoom(selected()) && event.target.validity.valid && event.target.value) {
            selected().height = Number(event.target.value);
        }
        syncInspector();
        draw();
    };
    for (const field of fields) {
        byId(field).onchange = () => {
            const item = selected();
            if (!item || isRoom(item)) return;
            const inputs = fields.map(name => byId(name));
            if (inputs.every(input => input.validity.valid && input.value)) {
                const values = inputs.map(input => Number(input.value));
                item.position = values.slice(0, 3);
                item.size = values.slice(3, 6);
                item.rotation = values[6];
                fitFloor();
            }
            syncInspector();
            draw();
        };
    }
    byId("delete-item").onclick = () => {
        const item = selected();
        if (!item) return;
        const key = isRoom(item) ? "rooms" : "objects";
        model[key] = model[key].filter(entry => entry.id !== item.id);
        fitFloor();
        select(null);
    };
    form.addEventListener("submit", event => {
        if (state.outline.length) {
            event.preventDefault();
            setStatus("Cerrá o cancelá el contorno antes de guardar.");
            return;
        }
        savedField.value = JSON.stringify(model);
        try {
            sessionStorage.setItem(draftKey, savedField.value);
        } catch {
            // The form can still submit when browser storage is blocked.
        }
    });
    fitFloor();
    syncInspector();
    draw();
})();
