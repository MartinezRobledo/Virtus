"use strict";

(() => {
    const byId = id => document.getElementById(id);
    const form = byId("space-form");
    const savedField = byId("spatial-data");
    const saved = JSON.parse(savedField.value);
    const draftKey = "virtus-spatial-draft";
    const roomViewKey = "virtus-room-view";
    let model = saved;
    let initialRoom = "";
    try {
        if (form.dataset.restoreDraft === "1") {
            const draft = JSON.parse(sessionStorage.getItem(draftKey));
            if (draft?.version === saved.version) model = draft;
        } else {
            sessionStorage.removeItem(draftKey);
        }
        const lastRoom = sessionStorage.getItem(roomViewKey);
        if (model.rooms.some(room => room.id === lastRoom)) initialRoom = lastRoom;
    } catch {
        // The editor still works when browser storage is blocked.
    }
    const catalog = JSON.parse(byId("spatial-catalog").value);
    const floorCanvas = byId("floor-view");
    const viewCanvas = byId("perspective-view");
    const handles = byId("plan-handles");
    const elevationHandle = byId("raise-object");
    const fields = ["x", "y", "z", "width", "depth", "height", "rotation"];
    const fills = {
        desk: "#647c8c", corner_desk: "#647c8c", corner_desk_right: "#647c8c", table: "#ad7c57",
        chair: "#717e5d", computer: "#3f525d", bed: "#7c9bc0", sofa: "#7ea58b",
        armchair: "#a97a83", shelf: "#b7815a", book: "#ba654d",
        television: "#435462", fitness: "#867bb3", door: "#b78457", window: "#8fc4d7",
        picture_window: "#63aac4", balanced_flue_heater: "#d3b8a0", lamp: "#e6b463",
        plant: "#628b65", other: "#b28d77",
        wall_shelf: "#bc916a", server: "#414b58", router: "#556577", power_outlet: "#f4efe6",
        classical_guitar: "#c98e50", electric_guitar: "#9a4f58", music_keyboard: "#424853",
        pedestal_fan: "#72959a",
    };
    const grid = 25;
    const verticalScale = .83;
    const state = {selected: null, room: initialRoom, mode: "select", outline: [], yaw: -.62, margin: 0, drag: null};
    let floorBounds, camera, hits = [];

    const setStatus = message => { byId("space-status").textContent = message; };
    const snap = value => Math.max(-3000, Math.min(3000, Math.round(value / grid) * grid));
    const makeId = () => crypto.randomUUID();
    const selected = () => [...model.rooms, ...model.objects].find(item => item.id === state.selected);
    const isRoom = item => Boolean(item?.outline);
    const angleOf = value => ((Math.round(value) % 360) + 360) % 360;
    const limit = (value, min, max) => Math.max(min, Math.min(max, Math.round(value)));
    const byObjectId = id => model.objects.find(item => item.id === id);
    const outletMarker = 8;
    const focusedRoom = () => model.rooms.find(room => room.id === state.room);
    const visibleRooms = () => state.room ? [focusedRoom()] : model.rooms;
    const visibleObjects = () => {
        const room = focusedRoom();
        return room ? model.objects.filter(item => inside(room.outline, item.position, true)) : model.objects;
    };

    function localPoint(item, [x, y]) {
        const [cx, cy] = item.position;
        const a = item.rotation * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
        return [(x - cx) * c + (y - cy) * s, -(x - cx) * s + (y - cy) * c];
    }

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
        wall_shelf: [[0, 0, .58, 1, 1, 1], [.12, 0, 0, .17, .65, .58], [.83, 0, 0, .88, .65, .58]],
        server: [[0, 0, 0, 1, .97, 1], [.08, .97, .12, .92, 1, .84, "#313842"],
                 ...[.22, .38, .54, .70].map(z => [.19, .985, z, .78, 1, z + .04, "#7e8790"]),
                 [.7, .98, .89, .79, 1, .94, "#80c4ad"]],
        router: [[0, 0, 0, 1, 1, .23], [.05, .10, .19, .12, .22, 1], [.88, .10, .19, .95, .22, 1],
                 ...[.28, .44, .60].map(x => [x, .98, .10, x + .09, 1, .15, "#87c8ab"])],
        power_outlet: [[0, 0, 0, 1, .94, 1],
                       ...[.25, .65].flatMap(x => [[x, .95, .35, x + .09, 1, .66, "#545c5d"],
                                                   [x + .14, .95, .35, x + .23, 1, .66, "#545c5d"]])],
        classical_guitar: [[.42, .20, .34, .58, .91, .93, "#7e5033"], [.35, .12, .89, .65, .90, 1, "#7e5033"],
                           [.32, .96, .13, .68, 1, .17, "#623f2f"]],
        electric_guitar: [[.41, .21, .31, .59, .94, .94, "#3c3335"], [.42, .12, .90, .71, .94, 1],
                          ...[.19, .29].map(z => [.27, .95, z, .72, 1, z + .045, "#e9e1d9"])],
        music_keyboard: [[0, 0, 0, 1, 1, .86],
                         ...Array.from({length: 18}, (_, i) => {
                             const x = .04 + i * .051;
                             return [x, .38, .86, x + .047, .96, .94, "#eeede3"];
                         }),
                         ...Array.from({length: 17}, (_, i) => i).filter(i => ![2, 6].includes(i % 7))
                             .map(i => [.07 + i * .051, .38, .94, .102 + i * .051, .70, 1, "#28323b"])],
        pedestal_fan: [[.12, 0, 0, .88, 1, .055], [.46, .46, .055, .54, .55, .79],
                       [.44, .39, .71, .56, .71, .80, "#426771"]],
    };

    const circle = (x, z, rx, rz) => Array.from({length: 20}, (_, index) => {
        const angle = index * 2 * Math.PI / 20;
        return [x + rx * Math.cos(angle), z + rz * Math.sin(angle)];
    });
    const verticalShapes = {
        classical_guitar: [
            [[[.40, .59], [.70, .59], [.86, .51], [.89, .42], [.74, .34], [.93, .27], [1, .17],
              [.93, .08], [.76, .02], [.5, 0], [.24, .02], [.07, .08], [0, .17], [.07, .27],
              [.26, .34], [.11, .42], [.14, .51], [.30, .59]], .02, .96],
            [circle(.50, .38, .14, .054), .95, 1, "#543927"],
        ],
        electric_guitar: [
            [[[.37, .50], [.44, .36], [.60, .37], [.68, .58], [.81, .49], [.80, .37], [.96, .30],
              [1, .17], [.88, .05], [.62, 0], [.30, .01], [.08, .08], [0, .21], [.11, .32],
              [.20, .39], [.22, .60]], .05, .95],
        ],
        pedestal_fan: [[circle(.5, .82, .5, .18), .35, .73, "rgba(130, 171, 174, .66)"],
                       [circle(.5, .82, .12, .041), .73, .81, "#426771"]],
    };

    function bounds(points) {
        const xs = points.map(point => point[0]), ys = points.map(point => point[1]);
        return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    }

    function fitFloor() {
        const vertices = visibleRooms().flatMap(room => room.outline).concat(visibleObjects().flatMap(footprint));
        const [x1, y1, x2, y2] = bounds(state.room ? vertices : [[0, 0], [600, 420], ...vertices]);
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
        for (const room of visibleRooms()) {
            const vertices = room.outline.map(point);
            polygon(ctx, vertices, room.id === state.selected ? "#dce9da" : "rgba(230, 235, 223, .48)", "#567266", 2);
            const [left, top] = bounds(vertices);
            ctx.fillStyle = "#2b493b";
            ctx.fillText(room.label, left + 7, top + 17, 180);
        }
        const ordered = visibleObjects().slice().sort((a, b) => a.position[2] - b.position[2]);
        for (const item of ordered) {
            const vertices = footprint(item).map(point);
            const target = state.mode === "support" && catalog.objects[item.type].supports_objects;
            const outlined = target || item.id === state.selected;
            if (target) ctx.setLineDash([6, 4]);
            polygon(ctx, vertices, fills[item.type], outlined ? "#152f26" : "#645949", outlined ? 3 : 1);
            ctx.setLineDash([]);
            if (item.type === "desk") {
                path(ctx, projectFootprint(item, [[.69, .08], [.69, .92]]).map(point), false);
                ctx.strokeStyle = "#e3eced";
                ctx.setLineDash([3, 3]);
                ctx.stroke();
                ctx.setLineDash([]);
            }
            if (item.type === "power_outlet") {
                const [x, y] = point(item.position);
                ctx.beginPath();
                ctx.arc(x, y, outletMarker, 0, 2 * Math.PI);
                ctx.fillStyle = item.id === state.selected ? "#234f40" : "#f4efe6";
                ctx.fill();
                ctx.strokeStyle = "#545c5d";
                ctx.lineWidth = 1.5;
                ctx.stroke();
                ctx.fillStyle = item.id === state.selected ? "#fff" : "#545c5d";
                ctx.fillRect(x - 3, y - 3, 2, 6);
                ctx.fillRect(x + 1, y - 3, 2, 6);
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

    function rotateScenePoint([x, y, z], sin, cos) {
        return [x * cos - y * sin, (x * sin + y * cos) * .52 - z * verticalScale];
    }

    function drawScene() {
        const ctx = viewCanvas.getContext("2d");
        ctx.clearRect(0, 0, viewCanvas.width, viewCanvas.height);
        const sin = Math.sin(state.yaw), cos = Math.cos(state.yaw);
        const rotate = point => rotateScenePoint(point, sin, cos);
        const depth = ([x, y, z]) => x * sin + y * cos + z * .65;
        const mesh = [];
        const ground = [];
        const average = vertices => vertices.reduce((total, point) => total + depth(point), 0) / vertices.length;
        for (const room of visibleRooms()) {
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
        for (const item of visibleObjects()) {
            for (const part of furniture[item.type] || [undefined]) {
                const points = boxCorners(item, part);
                const faces = [[0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7], [4, 5, 6, 7]];
                for (const indexes of faces) {
                    mesh.push({vertices: indexes.map(index => points[index]), fill: part?.[6] || fills[item.type], item});
                }
            }
            for (const [outline, near, far, color = fills[item.type]] of verticalShapes[item.type] || []) {
                const sides = [near, far].map(y => projectFootprint(item, outline.map(([x]) => [x, y]))
                    .map(([x, worldY], index) => [x, worldY, item.position[2] + outline[index][1] * item.size[2]]));
                const [a, b] = sides;
                for (const vertices of sides) mesh.push({vertices, fill: color, item});
                for (let i = 0; i < a.length; i++) {
                    const next = (i + 1) % a.length;
                    mesh.push({vertices: [a[i], a[next], b[next], b[i]], fill: color, item});
                }
            }
        }
        if (!state.elevating && state.drag?.canvas !== viewCanvas) {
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
        positionElevation();
    }

    function positionElevation() {
        const item = selected();
        const canRaise = state.mode === "select" && item && !isRoom(item) && !item.support_id;
        const elevation = byId("scene-elevation");
        elevationHandle.hidden = elevation.hidden = !canRaise;
        if (!canRaise || !viewCanvas.clientWidth) return;
        const {projection, sin, cos} = camera;
        const [x, y, z] = item.position;
        const [px, py] = projection.forward(...rotateScenePoint([x, y, z + item.size[2]], sin, cos));
        const pad = 18 * viewCanvas.width / viewCanvas.clientWidth;
        elevationHandle.style.left = `${100 * limit(px, pad, viewCanvas.width - pad) / viewCanvas.width}%`;
        elevationHandle.style.top = `${100 * limit(py - 1.4 * pad, pad, viewCanvas.height - pad) / viewCanvas.height}%`;
        elevation.value = `Base a ${z} cm del piso`;
    }

    function elevationChange(item) {
        const follow = followSurface(item);
        const hasLoad = model.objects.some(child => child.support_id === item.id);
        return z => {
            item.position[2] = limit(z, 0, hasLoad ? 1000 - item.size[2] : 1000);
            follow();
        };
    }

    function inside(vertices, [x, y], includeBoundary = false) {
        let result = false;
        for (const [index, [a, b]] of vertices.entries()) {
            const [c, d] = vertices[(index + 1) % vertices.length];
            if (includeBoundary && (c - a) * (y - b) === (d - b) * (x - a)
                && Math.min(a, c) <= x && x <= Math.max(a, c) && Math.min(b, d) <= y && y <= Math.max(b, d)) return true;
            if ((b > y) !== (d > y) && x < ((c - a) * (y - b)) / (d - b) + a) result = !result;
        }
        return result;
    }

    function surfaceAt(point) {
        return visibleObjects().filter(item => catalog.objects[item.type].supports_objects
            && item.position[2] + item.size[2] <= 1000 && inside(footprint(item), point))
            .sort((a, b) => (b.position[2] + b.size[2]) - (a.position[2] + a.size[2]))[0];
    }

    function restOn(item, surface) {
        if (surface) {
            item.support_id = surface.id;
            item.position[2] = surface.position[2] + surface.size[2];
        } else {
            delete item.support_id;
            item.position[2] = 0;
        }
    }

    function followSurface(item) {
        const rotation = item.rotation;
        const children = model.objects.filter(child => child.support_id === item.id).map(child => {
            const [u, v] = localPoint(item, child.position);
            return {child, relative: [u / item.size[0] + .5, v / item.size[1] + .5], angle: child.rotation};
        });
        return () => {
            for (const {child, relative, angle} of children) {
                const point = projectFootprint(item, [relative])[0].map(value => limit(value, -3000, 3000));
                const outline = footprint(item);
                const [x, y] = point;
                const insidePoint = [point, [x - 1, y], [x + 1, y], [x, y - 1], [x, y + 1]]
                    .find(candidate => candidate.every(value => Math.abs(value) <= 3000) && inside(outline, candidate));
                child.position.splice(0, 2, ...(insidePoint || point));
                child.rotation = angleOf(angle + item.rotation - rotation);
                if (item.position[2] + item.size[2] <= 1000 && insidePoint) restOn(child, item);
                else restOn(child);
            }
        };
    }

    function translateRoom(room) {
        const otherRooms = model.rooms.filter(other => other.id !== room.id);
        const origin = room.outline.map(point => point.slice());
        const objects = model.objects.filter(item => {
            const reference = byObjectId(item.support_id) || item;
            return inside(origin, reference.position, true)
                && !otherRooms.some(other => inside(other.outline, reference.position, true));
        }).map(item => ({item, position: item.position.slice()}));
        const [left, top, right, bottom] = bounds(origin.concat(objects.map(({position}) => position)));
        return (x, y) => {
            const dx = limit(x, -3000 - left, 3000 - right);
            const dy = limit(y, -3000 - top, 3000 - bottom);
            room.outline = origin.map(([a, b]) => [a + dx, b + dy]);
            for (const {item, position: [a, b, z]} of objects) item.position = [a + dx, b + dy, z];
        };
    }

    function wallPlacement(item, [x, y]) {
        let nearest = null;
        for (const room of visibleRooms()) {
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
                const offset = catalog.objects[item.type].wall_inset ? 0 : item.size[1] / 2;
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
        positionHandles();
    }

    function positionHandles() {
        const item = selected();
        if (!item) return;
        const projection = makeProjection(floorCanvas, floorBounds, 24);
        const actions = byId("plan-actions");
        if (state.mode !== "select") return;
        if (!actions.hidden) {
            const support = byObjectId(item.support_id);
            byId("plan-measures").textContent = `${item.size.join(" × ")} cm · ${item.rotation}°`
                + (support ? ` · Sobre ${support.label}` : item.position[2] ? ` · Base a ${item.position[2]} cm` : "");
            byId("put-on-floor").hidden = item.position[2] === 0 && !item.support_id;
        }
        for (const handle of handles.children) {
            const {kind, vertex} = handle.dataset;
            const movingRoom = kind === "move-room";
            const extent = movingRoom ? bounds(item.outline) : null;
            const points = kind === "vertex" ? [item.outline[Number(vertex)]]
                : movingRoom ? [[(extent[0] + extent[2]) / 2, (extent[1] + extent[3]) / 2]]
                : projectFootprint(item, kind === "resize" ? [[1, 1], [.5, .5]]
                    : kind === "rotate" ? [[.5, 0], [.5, .5]] : [[0, 1], [.5, .5]]);
            let [x, y] = projection.forward(...points[0]);
            if (points.length > 1) {
                const [cx, cy] = projection.forward(...points[1]);
                const offset = (kind === "rotate" ? 27 : 19) * floorCanvas.width / floorCanvas.clientWidth;
                const length = Math.hypot(x - cx, y - cy) || 1;
                x += offset * (x - cx) / length;
                y += offset * (y - cy) / length;
            }
            const pad = 17 * floorCanvas.width / floorCanvas.clientWidth;
            handle.style.left = `${100 * limit(x, pad, floorCanvas.width - pad) / floorCanvas.width}%`;
            handle.style.top = `${100 * limit(y, pad, floorCanvas.height - pad) / floorCanvas.height}%`;
        }
    }

    function refreshHandles() {
        handles.replaceChildren();
        const item = selected(), enabled = item && state.mode === "select";
        byId("plan-actions").hidden = !enabled || isRoom(item);
        if (!enabled) return;
        if (isRoom(item)) {
            item.outline.forEach((_, index) => addHandle("vertex", String(index + 1), `Mover vértice ${index + 1}`, index));
            addHandle("move-room", "✥", "Mover ambiente");
        } else {
            addHandle("resize", "↘", "Cambiar ancho y profundidad");
            addHandle("rotate", "↻", "Girar objeto");
            addHandle("height", "↕", "Cambiar altura del objeto");
            byId("pick-support").hidden = !catalog.objects[item.type].can_rest_on_surface;
        }
    }

    function addHandle(kind, icon, label, vertex) {
        const handle = document.createElement("button");
        handle.type = "button";
        handle.className = "spatial-handle";
        handle.textContent = icon;
        handle.title = label;
        handle.setAttribute("aria-label", label);
        handle.dataset.kind = kind;
        if (vertex !== undefined) handle.dataset.vertex = vertex;
        handle.addEventListener("pointerdown", event => {
            event.preventDefault();
            handle.focus({preventScroll: true});
            const item = selected();
            const projection = makeProjection(floorCanvas, floorBounds, 24);
            const start = pointer(event, floorCanvas);
            const translate = kind === "move-room" ? translateRoom(item) : null;
            const origin = kind === "vertex" ? item.outline[vertex].slice() : item.position?.slice();
            const size = item.size?.slice();
            const rotation = item.rotation;
            const localStart = size && localPoint(item, projection.back(...start));
            const follow = followSurface(item);
            handle.setPointerCapture(event.pointerId);
            const move = current => {
                const [x, y] = pointer(current, floorCanvas);
                if (translate) {
                    const step = current.shiftKey ? grid : 1;
                    translate(Math.round((x - start[0]) / (projection.scale * step)) * step,
                              Math.round((y - start[1]) / (projection.scale * step)) * step);
                } else if (kind === "vertex") {
                    item.outline[vertex] = [snap(origin[0] + (x - start[0]) / projection.scale),
                                            snap(origin[1] + (y - start[1]) / projection.scale)];
                } else if (kind === "rotate") {
                    const [cx, cy] = projection.forward(...origin);
                    const delta = Math.atan2(y - cy, x - cx) - Math.atan2(start[1] - cy, start[0] - cx);
                    item.rotation = angleOf(Math.round((rotation + delta * 180 / Math.PI) / 5) * 5);
                } else if (kind === "height") {
                    item.size[2] = limit(size[2] + (start[1] - y) / projection.scale, 1, 1000);
                } else {
                    const [u, v] = localPoint(item, projection.back(x, y));
                    item.size[0] = limit(size[0] + 2 * (u - localStart[0]), 1, 1000);
                    item.size[1] = limit(size[1] + 2 * (v - localStart[1]), 1, 1000);
                }
                follow();
                draw();
            };
            handle.addEventListener("pointermove", move);
            handle.addEventListener("lostpointercapture", () => {
                handle.removeEventListener("pointermove", move);
                fitFloor();
                syncInspector();
                draw();
            }, {once: true});
        });
        handle.addEventListener("keydown", event => {
            const direction = {ArrowUp: -1, ArrowDown: 1, ArrowLeft: -1, ArrowRight: 1}[event.key];
            if (!direction) return;
            event.preventDefault();
            const item = selected(), follow = followSurface(item), horizontal = /Left|Right/.test(event.key);
            if (kind === "move-room") {
                const step = direction * (event.shiftKey ? grid : 5);
                translateRoom(item)(horizontal ? step : 0, horizontal ? 0 : step);
            } else if (kind === "vertex") {
                const point = item.outline[vertex], axis = horizontal ? 0 : 1;
                point[axis] = limit(point[axis] + direction * grid, -3000, 3000);
            } else if (kind === "rotate") {
                item.rotation = angleOf(item.rotation + direction * 5);
            } else {
                const axis = kind === "height" ? 2 : horizontal ? 0 : 1;
                const step = (kind === "height" && !horizontal) ? -5 : 5;
                item.size[axis] = limit(item.size[axis] + direction * step, 1, 1000);
            }
            follow();
            fitFloor();
            syncInspector();
            draw();
        });
        handles.append(handle);
    }

    function syncInspector() {
        const dropdown = byId("selection");
        dropdown.replaceChildren(new Option("Elegí un ambiente u objeto", ""));
        for (const item of [...visibleRooms(), ...visibleObjects()]) dropdown.add(new Option(item.label, item.id));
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
        refreshHandles();
        draw();
        if (state.mode === "select") setStatus(selectionHint());
    }

    function selectionHint() {
        return isRoom(selected())
            ? "Arrastrá ✥ para mover el ambiente con sus objetos, o un vértice para ajustar el contorno."
            : "Seleccioná un elemento. Arrastrá sus controles para cambiar las medidas o el giro.";
    }

    function syncRoomPicker() {
        const picker = byId("room-view");
        picker.replaceChildren(new Option("Todo el plano", ""));
        for (const room of model.rooms) picker.add(new Option(room.label, room.id));
        picker.value = state.room;
        picker.disabled = model.rooms.length === 0;
    }

    function showRoom(id, selection = null) {
        state.room = id;
        state.selected = selection;
        state.margin = 0;
        try {
            sessionStorage.setItem(roomViewKey, id);
        } catch {
            // The view still works when browser storage is blocked.
        }
        syncRoomPicker();
        fitFloor();
        syncInspector();
        changeMode("select");
    }

    function createRoom(outline) {
        const type = byId("new-room-type").value;
        const base = type === "other" ? "Ambiente" : catalog.rooms[type];
        let label = base, number = 2;
        while (model.rooms.some(room => room.label === label)) label = `${base} ${number++}`;
        const item = {id: makeId(), type, label, outline, height: 250};
        model.rooms.push(item);
        showRoom(item.id, item.id);
        setStatus(`${label} agregado. Ajustá las esquinas o colocá objetos en el ambiente.`);
    }

    function changeMode(mode) {
        state.mode = mode;
        state.outline = [];
        byId("drawing-tools").hidden = mode !== "draw";
        const wallObject = catalog.objects[byId("palette").value].mount === "wall";
        setStatus(mode === "draw" ? "Marcá las esquinas en el plano y cerrá el contorno."
            : mode === "support" ? "Tocá un punto sobre la mesa, el escritorio o la repisa. Esc cancela."
            : mode === "place" && wallObject ? "Tocá cerca de una pared para alinear el objeto."
            : mode === "place" ? "Tocá el lugar del objeto en el plano."
            : selectionHint());
        refreshHandles();
        draw();
    }

    function startDrag(event, canvas, item) {
        if (!item || isRoom(item)) return;
        state.drag = {canvas, item, start: pointer(event, canvas), original: item.position.slice(), follow: followSurface(item)};
        canvas.setPointerCapture(event.pointerId);
    }

    floorCanvas.addEventListener("pointerdown", event => {
        const projection = makeProjection(floorCanvas, floorBounds, 24);
        const screen = pointer(event, floorCanvas);
        const raw = projection.back(...screen);
        const [x, y] = raw.map(snap);
        const exact = raw.map(value => limit(value, -3000, 3000));
        if (state.mode === "support") {
            const item = selected(), surface = surfaceAt(exact);
            if (!surface) return setStatus("Elegí un punto dentro de una de las superficies marcadas. Esc cancela.");
            item.position.splice(0, 2, ...exact);
            restOn(item, surface);
            changeMode("select");
            select(item.id);
            return;
        }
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
            const surface = definition.can_rest_on_surface && surfaceAt(exact);
            if (surface) {
                item.position.splice(0, 2, ...exact);
                restOn(item, surface);
            }
            const room = focusedRoom();
            if (room && !inside(room.outline, item.position, true)) {
                return setStatus("Tocá dentro del ambiente o elegí Todo el plano para colocar objetos afuera.");
            }
            model.objects.push(item);
            changeMode("select");
            select(item.id);
            return;
        }
        const item = visibleObjects().slice().reverse().sort((a, b) => b.position[2] - a.position[2])
            .find(object => {
                if (object.type === "power_outlet") {
                    const [px, py] = projection.forward(...object.position);
                    if (Math.hypot(screen[0] - px, screen[1] - py) <= outletMarker + 3) return true;
                }
                return inside(footprint(object), raw);
            })
            || visibleRooms().find(room => inside(room.outline, raw, true));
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
            const {item, start, original, follow} = state.drag;
            const [x, y] = pointer(event, canvas);
            let dx = x - start[0], dy = y - start[1];
            if (!state.drag.moved && Math.hypot(dx, dy) < 4) return;
            state.drag.moved = true;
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
            const point = [original[0] + dx, original[1] + dy].map(value => limit(value, -3000, 3000));
            const surface = catalog.objects[item.type].can_rest_on_surface && surfaceAt(point);
            const room = focusedRoom();
            let target = surface ? point : point.map(snap);
            if (room && !inside(room.outline, target, true)) {
                if (!inside(room.outline, point, true)) return;
                target = point;
            }
            item.position = [...target, item.position[2]];
            if (surface || item.support_id) restOn(item, surface);
            follow();
            draw();
        });
        canvas.addEventListener("lostpointercapture", () => {
            if (state.drag?.canvas === canvas) {
                state.drag = null;
                fitFloor();
                syncInspector();
                draw();
            }
        });
    }

    byId("draw-room").onclick = () => {
        if (model.rooms.length >= 24) return setStatus("El plano admite hasta 24 ambientes.");
        if (state.mode === "draw") return;
        showRoom("");
        changeMode("draw");
    };
    byId("undo-point").onclick = () => { state.outline.pop(); draw(); };
    byId("cancel-drawing").onclick = () => changeMode("select");
    byId("finish-room").onclick = () => {
        if (state.outline.length < 3) return setStatus("Marcá al menos tres vértices.");
        createRoom(state.outline.slice());
    };
    byId("room-view").onchange = event => {
        if (state.outline.length) {
            event.target.value = state.room;
            return setStatus("Cerrá o cancelá el contorno antes de cambiar de ambiente.");
        }
        showRoom(event.target.value, event.target.value ? null : state.room);
    };
    byId("default-room").onclick = () => {
        if (model.rooms.length >= 24) return setStatus("El plano admite hasta 24 ambientes.");
        if (state.outline.length) return setStatus("Cerrá o cancelá el contorno que estás dibujando.");
        const used = model.rooms.flatMap(room => room.outline).concat(model.objects.flatMap(footprint));
        const [left, top, right, bottom] = bounds(used.length ? used : [[0, 0]]);
        const width = 350, depth = 300;
        const locations = used.length ? [[right + 25, top], [left - width - 25, top],
                                        [left, bottom + 25], [left, top - depth - 25]] : [[0, 0]];
        const available = locations.map(point => point.map(value => Math.round(value)))
            .find(([x, y]) => x >= -3000 && y >= -3000 && x + width <= 3000 && y + depth <= 3000);
        if (!available) return setStatus("Dibujá el contorno en un área libre del plano.");
        const [x, y] = available;
        createRoom([[x, y], [x + width, y], [x + width, y + depth], [x, y + depth]]);
    };
    byId("add-object").onclick = () => {
        if (state.outline.length) return setStatus("Cerrá o cancelá el contorno antes de colocar objetos.");
        changeMode("place");
    };
    byId("pick-support").onclick = () => changeMode("support");
    byId("put-on-floor").onclick = () => {
        const item = selected(), follow = followSurface(item);
        restOn(item);
        follow();
        select(item.id);
    };
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && state.mode === "support") changeMode("select");
    });
    window.addEventListener("resize", () => {
        positionHandles();
        positionElevation();
    });
    byId("palette").onchange = () => { if (state.mode === "place") changeMode("place"); };
    byId("rotate-left").onclick = () => { state.yaw -= Math.PI / 8; drawScene(); };
    byId("rotate-right").onclick = () => { state.yaw += Math.PI / 8; drawScene(); };
    elevationHandle.addEventListener("pointerdown", event => {
        event.preventDefault();
        elevationHandle.focus({preventScroll: true});
        const item = selected();
        const change = elevationChange(item);
        const [, startY] = pointer(event, viewCanvas);
        const base = item.position[2], scale = camera.projection.scale * verticalScale;
        state.elevating = true;
        elevationHandle.setPointerCapture(event.pointerId);
        const move = current => {
            const [, y] = pointer(current, viewCanvas);
            change(base + (startY - y) / scale);
            draw();
        };
        elevationHandle.addEventListener("pointermove", move);
        elevationHandle.addEventListener("lostpointercapture", () => {
            elevationHandle.removeEventListener("pointermove", move);
            state.elevating = false;
            syncInspector();
            draw();
        }, {once: true});
    });
    elevationHandle.addEventListener("keydown", event => {
        if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
        event.preventDefault();
        const item = selected();
        const step = event.shiftKey ? 25 : 5;
        elevationChange(item)(item.position[2] + (event.key === "ArrowUp" ? step : -step));
        syncInspector();
        draw();
    });
    byId("expand-plan").onclick = () => { state.margin += 200; fitFloor(); draw(); };
    byId("selection").onchange = event => select(event.target.value);
    byId("element-label").onchange = event => {
        if (!selected()) return;
        const label = event.target.value.trim();
        if (label) selected().label = label;
        syncRoomPicker();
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
                const follow = followSurface(item);
                item.position = values.slice(0, 3);
                item.size = values.slice(3, 6);
                item.rotation = values[6];
                const support = byObjectId(item.support_id);
                if (support && (item.position[2] !== support.position[2] + support.size[2]
                    || !inside(footprint(support), item.position))) delete item.support_id;
                follow();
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
        model.objects.filter(entry => entry.support_id === item.id).forEach(entry => restOn(entry));
        if (item.id === state.room) return showRoom("");
        syncRoomPicker();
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
    syncRoomPicker();
    fitFloor();
    syncInspector();
    draw();
})();
