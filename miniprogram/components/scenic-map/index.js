const api = require("../../utils/api");
const flow = require("../../utils/scenic-flow");
Component({
  properties: { full: { type: Boolean, value: false } },
  data: {
    mode: "geo",
    center: null,
    markers: [],
    spots: [],
    selected: null,
    guideImage: "",
    guideWidth: 300,
    guideHeight: 300,
    guideSpots: [],
    showLocation: false,
    error: "",
    notice: "",
    loading: true,
    query: "",
    showSpotAtlas: false,
    filteredSpots: [],
    site: {},
    offline: false,
    guideScale: 1,
    guideX: 0,
    guideY: 0,
    flowModel: null,
    flowRows: [],
    flowCircles: [],
    flowMinute: 720,
    flowClock: "12:00",
    flowTip: "",
    showFlowSource: false,
    visitDates: [],
    visitHours: [],
    visitDateIndex: 0,
    visitHourIndex: 0,
    visitRows: [],
    visitTotal: 0,
    visitRecords: 0,
    visitError: "",
    showVisits: false,
  },
  lifetimes: {
    attached() {
      this.load();
    },
    detached() {
      this.flowHidden = true;
      this.stopFlowClock();
      this.sequence = (this.sequence || 0) + 1;
    },
  },
  pageLifetimes: {
    hide() {
      this.flowHidden = true;
      this.stopFlowClock();
    },
    show() {
      this.flowHidden = false;
      if (this.data.flowModel) this.startFlowClock();
    },
  },
  methods: {
    async load() {
      const sequence = (this.sequence = (this.sequence || 0) + 1);
      try {
        const boot = await getApp().loadBootstrap();
        if (sequence !== this.sequence) return;
        const spots = boot.spots.map((s) => ({
          ...s,
          images: s.images.map(api.media),
        }));
        const sorted = spots
          .filter((s) => s.geo)
          .sort(
            (a, b) =>
              (b.rating ? b.rating.avg : -1) - (a.rating ? a.rating.avg : -1),
          );
        const markers = sorted.map((s, i) => ({
          id: i + 1,
          ...s.geo,
          iconPath: "/assets/map-pin.png",
          width: 26,
          height: 34,
          title: s.name,
          label: {
            content: String(i + 1),
            color: "#7651bc",
            bgColor: "#ffffff",
            padding: 6,
            borderRadius: 8,
          },
          callout: { content: s.name, display: "BYCLICK", padding: 8 },
        }));
        const old = getApp().globalData.mapState,
          restore = old && old.revision === boot.revision ? old : null;
        this.setData({
          center: restore ? restore.center : boot.center,
          spots,
          filteredSpots: spots,
          site: boot.site,
          offline: !!boot.offline,
          flowModel: boot.flow_model || null,
          query: "",
          loading: false,
          error: "",
          notice: "",
          markers,
          markerSpots: sorted,
          guideImage: api.media(boot.site.guide_image),
          mode: restore
            ? restore.mode
            : boot.site.guide_image
              ? "guide"
              : "geo",
          selected: restore
            ? spots.find((s) => s.id === restore.selectedId) || null
            : null,
        });
        this.initialCenter = boot.center;
        this.revision = boot.revision;
        this.guideSize = boot.site.guide_size;
        if (restore && Number.isFinite(restore.flowMinute)) {
          this.flowManual = !!restore.flowManual;
          this.setData({ flowMinute: restore.flowMinute });
        }
        const requested = getApp().globalData.mapSpot;
        if (requested) {
          getApp().globalData.mapSpot = "";
          const selected = spots.find((s) => s.name === requested);
          if (selected)
            this.setData({
              selected,
              ...(selected.geo && this.data.mode === "geo"
                ? { center: selected.geo }
                : {}),
            });
        }
        if (this.flowManual) this.applyFlow(this.data.flowMinute);
        else this.flowNow();
        this.startFlowClock();
        this.setData({}, () => this.measure());
        this.loadVisits(sequence);
      } catch (e) {
        if (sequence === this.sequence)
          this.setData({ loading: false, error: e.message });
      }
    },
    applyFlow(minute) {
      const result = flow.evaluate(
        this.data.flowModel,
        this.data.spots,
        minute,
      );
      const byName = new Map(result.rows.map((row) => [row.name, row]));
      const decorate = (spot) => {
        const row = byName.get(spot.name);
        return {
          ...spot,
          flowPercent: row ? row.percent : null,
          flowColor: row ? row.color : "#7958bf",
          flowGlow: row ? row.glow : "transparent",
          flowHalo: row ? row.halo : 0,
        };
      };
      const spots = this.data.spots.map(decorate);
      this.setData({
        spots,
        selected: this.data.selected
          ? spots.find((spot) => spot.id === this.data.selected.id) || null
          : null,
        filteredSpots: spots.filter(
          (spot) =>
            spot.name.includes(this.data.query) ||
            spot.desc.includes(this.data.query),
        ),
        guideSpots: this.data.guideSpots.map(decorate),
        flowRows: result.rows,
        flowTip: result.tip,
        flowMinute: result.minute || minute,
        flowClock: result.clock || flow.clock(minute),
        flowCircles: spots
          .filter((spot) => spot.geo && byName.has(spot.name))
          .map((spot) => ({
            ...spot.geo,
            color: spot.flowColor,
            fillColor: spot.flowGlow,
            radius: 10 + byName.get(spot.name).pressure * 20,
            strokeWidth: 1,
          })),
      });
      const saved = getApp().globalData.mapState;
      if (saved && saved.revision === this.revision) {
        saved.flowMinute = this.data.flowMinute;
        saved.flowManual = !!this.flowManual;
      }
    },
    flowChange(e) {
      this.flowManual = true;
      this.applyFlow(Number(e.detail.value));
    },
    flowNow() {
      this.flowManual = false;
      const now = new Date();
      this.applyFlow(now.getHours() * 60 + now.getMinutes());
    },
    toggleFlowSource() {
      this.setData({ showFlowSource: !this.data.showFlowSource });
    },
    startFlowClock() {
      this.stopFlowClock();
      if (this.data.flowModel && !this.flowHidden)
        this.flowTimer = setInterval(() => {
          if (!this.flowManual) this.flowNow();
        }, 30000);
    },
    stopFlowClock() {
      if (this.flowTimer) {
        clearInterval(this.flowTimer);
        this.flowTimer = null;
      }
    },
    async loadVisits(sequence) {
      try {
        const visits = await api.request("/demo-visits", { anonymous: true });
        if (sequence !== this.sequence) return;
        this.visits = visits;
        this.setData({
          visitDates: visits.dates,
          visitHours: visits.hours.map(
            (hour) => String(hour).padStart(2, "0") + ":00",
          ),
          visitDateIndex: Math.max(0, visits.dates.length - 1),
          visitHourIndex: Math.max(
            0,
            Math.min(12, Math.floor(this.data.flowMinute / 60) - 7),
          ),
          visitRecords: visits.source_records,
          visitError: "",
        });
        this.updateVisits();
      } catch (error) {
        if (sequence === this.sequence)
          this.setData({
            visitError: "演示客流资料暂时无法加载，可下拉刷新重试。",
          });
      }
    },
    updateVisits() {
      const rows = flow.visitRows(
        this.visits,
        this.data.visitDateIndex,
        this.data.visitHourIndex,
      );
      this.setData({
        visitRows: rows,
        visitTotal: rows.reduce((sum, row) => sum + row.visits, 0),
      });
    },
    pickVisit(e) {
      this.setData({ [e.currentTarget.dataset.field]: Number(e.detail.value) });
      this.updateVisits();
    },
    toggleVisits() {
      this.setData({ showVisits: !this.data.showVisits });
    },
    measure() {
      this.createSelectorQuery()
        .select(".canvas")
        .boundingClientRect((rect) => {
          if (!rect) return;
          const size = this.guideSize || [],
            ratio = size.length === 2 ? size[1] / size[0] : 1;
          this.setData({
            guideWidth: rect.width,
            guideHeight: rect.width * ratio,
            guideX: 0,
            guideY: Math.max(0, (rect.height - rect.width * ratio) / 2),
            guideSpots: this.data.spots
              .filter((s) => s.px && size.length === 2)
              .map((s) => ({
                ...s,
                left: (s.px[0] / size[0]) * 100,
                top: (s.px[1] / size[1]) * 100,
              })),
          });
        })
        .exec();
    },
    change(e) {
      const mode = e.currentTarget.dataset.mode;
      if (mode === "geo" && !this.data.center) {
        this.setData({
          notice: "该景区尚未录入地理坐标，可先浏览导览图与景点资料。",
        });
        return;
      }
      this.setData({ mode, notice: "", guideScale: 1 }, () => this.measure());
    },
    toggleSpotAtlas() {
      this.setData({ showSpotAtlas: !this.data.showSpotAtlas });
    },
    search(e) {
      const query = e.detail.value.trim();
      this.setData({
        query,
        showSpotAtlas: true,
        filteredSpots: this.data.spots.filter(
          (s) => s.name.includes(query) || s.desc.includes(query),
        ),
      });
    },
    zoom(e) {
      this.setData({
        guideScale: Math.max(
          1,
          Math.min(
            4,
            this.data.guideScale + Number(e.currentTarget.dataset.step),
          ),
        ),
      });
    },
    scaled(e) {
      this.setData({ guideScale: e.detail.scale });
    },
    mapError() {
      this.setData(
        {
          mode: this.data.guideImage ? "guide" : "geo",
          notice:
            "微信在线地图暂时不可用，请检查网络及小程序地图权限。导览图仍可浏览。",
        },
        () => this.measure(),
      );
    },
    imageError() {
      this.setData({
        guideImage: "",
        notice: "导览图读取失败，请重试或切换真实地图。",
      });
    },
    retry() {
      this.load();
    },
    reset() {
      this.setData(
        { center: this.initialCenter, guideScale: 1, selected: null },
        () => this.measure(),
      );
    },
    ask() {
      if (this.data.selected)
        getApp().globalData.askSpot = this.data.selected.name;
      this.setData({ selected: null });
      wx.switchTab({ url: "/pages/guide/index" });
    },
    closeDetail() {
      this.setData({ selected: null });
    },
    marker(e) {
      const markerSpot = this.data.markerSpots[e.detail.markerId - 1];
      this.setData({
        selected: markerSpot
          ? this.data.spots.find((spot) => spot.id === markerSpot.id) || null
          : null,
      });
    },
    spot(e) {
      const selected = this.data.spots.find(
        (s) => s.id === e.currentTarget.dataset.id,
      );
      this.setData({
        selected,
        ...(selected && selected.geo && this.data.mode === "geo"
          ? { center: selected.geo }
          : {}),
      });
    },
    async locate() {
      try {
        await api.privacy();
        const p = await new Promise((resolve, reject) =>
          wx.getLocation({ type: "gcj02", success: resolve, fail: reject }),
        );
        this.setData({
          center: { latitude: p.latitude, longitude: p.longitude },
          showLocation: true,
          mode: "geo",
        });
      } catch (e) {
        api.showError(
          new Error("未取得位置。请检查微信的位置授权；也可手动选择景点。"),
        );
      }
    },
    fullscreen() {
      if (this.data.full) {
        wx.navigateBack();
        return;
      }
      const open = () => {
        getApp().globalData.mapState = {
          revision: this.revision,
          center: this.data.center,
          mode: this.data.mode,
          selectedId: this.data.selected && this.data.selected.id,
          flowMinute: this.data.flowMinute,
          flowManual: !!this.flowManual,
        };
        wx.navigateTo({ url: "/pages/map-full/index" });
      };
      if (this.data.mode === "geo" && this.data.center) {
        wx.createMapContext("native-map", this).getCenterLocation({
          success: (point) => {
            this.setData({ center: point });
            open();
          },
          fail: open,
        });
      } else open();
    },
    preview() {
      if (this.data.selected && this.data.selected.images.length)
        wx.previewImage({ urls: this.data.selected.images });
    },
    route() {
      wx.navigateTo({ url: "/pages/routes/index" });
    },
    review() {
      if (this.data.selected)
        getApp().globalData.reviewSpot = this.data.selected.name;
      this.setData({ selected: null });
      wx.switchTab({ url: "/pages/reviews/index" });
    },
  },
});
